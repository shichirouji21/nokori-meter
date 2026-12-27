-- | Each GET client has one fixed origin and its own request policy.
-- TLS verifies the certificate chain and host name against a store
-- nokori loads itself ("Nokori.Trust"). The library's system-store loader,
-- which can start a process, is never used.
-- Proxies from the environment are ignored and redirects are not followed.
-- Each request has a deadline and a bound on the response size.
module Nokori.Seam.Http
  ( Endpoint (..)
  , anthropic
  , openRouter
  , validAnthropicCredential
  , validOpenRouterKey
  , Request (..)
  , Response (..)
  , HttpFailure (..)
  , Http (..)
  , HttpLimits (..)
  , defaultHttpLimits
  , allowedPaths
  , loadTrust
  , newHttp
  , newHttpFor
  , newOpenRouterHttp
  , newHttpForOpenRouter
  ) where

import Control.Exception (SomeAsyncException, SomeException, fromException, throwIO, try)
import Control.Monad (filterM)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import qualified Data.ByteString.Char8 as BC
import qualified Data.CaseInsensitive as CI
import Data.List (nub, partition)
import Data.X509.CertificateStore (CertificateStore, listCertificates, readCertificateStore)
import qualified Network.Connection as NC (TLSSettings (TLSSettings))
import Network.Connection.Internal (ConnectionContext (ConnectionContext))
import qualified Network.HTTP.Client as H
  ( HttpException (..)
  , HttpExceptionContent (..)
  , ManagerSettings (managerResponseTimeout)
  , Request (..)
  , Response (..)
  , brRead
  , defaultManagerSettings
  , defaultRequest
  , managerSetProxy
  , newManager
  , noProxy
  , responseTimeoutMicro
  , withResponse
  )
import qualified Network.HTTP.Client.TLS as HT (mkManagerSettingsContext)
import Network.HTTP.Types (renderSimpleQuery)
import Network.HTTP.Types.Status (statusCode)
import qualified Network.TLS as TLS (ClientParams (..), Shared (..), defaultParamsClient, defaultShared, defaultSupported)
import System.Directory (doesFileExist)
import System.Timeout (timeout)

import Nokori.Trust (TrustChoice (..), chooseTrust, systemBundles)

data Endpoint = Endpoint
  { endpointTls :: !Bool
  , endpointHost :: !String
  , endpointPort :: !Int
  }
  deriving stock (Eq, Show)

anthropic :: Endpoint
anthropic = Endpoint True "api.anthropic.com" 443

openRouter :: Endpoint
openRouter = Endpoint True "openrouter.ai" 443

-- | A GET request with a path, query and headers.
data Request = Request
  { requestPath :: !ByteString
  , requestQuery :: ![(ByteString, ByteString)]
  , requestHeaders :: ![(ByteString, ByteString)]
  }
  deriving stock (Eq)

-- | Shows the path and the names of query parameters and headers, never
-- their values (the authorization header carries the token).
instance Show Request where
  showsPrec d r =
    showParen (d > 10) $
      showString "Request "
        . showsPrec 11 (requestPath r)
        . showString " query "
        . showsPrec 11 (map fst (requestQuery r))
        . showString " headers "
        . showsPrec 11 (map fst (requestHeaders r))

data Response = Response
  { responseStatus :: !Int
  , responseBody :: !ByteString
  }
  deriving stock (Eq, Show)

data HttpFailure
  = -- | Refused before any connection by the origin's request policy.
    HttpRefused
  | -- | No usable trusted certificates.
    HttpTrustUnavailable
  | HttpTimeout
  | -- | Connection, name resolution or TLS failure.
    HttpNetwork
  | HttpTooLarge
  deriving stock (Eq, Show)

newtype Http = Http {httpGet :: Request -> IO (Either HttpFailure Response)}

data HttpLimits = HttpLimits
  { httpSeconds :: !Double
  , httpMaxBody :: !Int
  }
  deriving stock (Eq, Show)

-- | 10 seconds per request, at most 1 MiB of response body.
defaultHttpLimits :: HttpLimits
defaultHttpLimits = HttpLimits 10 1048576

-- | The only paths allowed on the Anthropic client.
allowedPaths :: [ByteString]
allowedPaths = usagePath : map fst adminPaths

usagePath :: ByteString
usagePath = "/api/oauth/usage"

adminPaths :: [(ByteString, [ByteString])]
adminPaths =
  [ ("/v1/organizations/spend_limits/effective", ["user_ids[]", "period[]", "limit", "page"])
  , ("/v1/organizations/analytics/cost", ["starting_at", "actor_ids[]", "group_by[]", "limit", "page"])
  ]

-- | Anthropic credentials are opaque visible ASCII. An OpenRouter key
-- must never go to Anthropic, even as an OAuth bearer or a forced admin key.
validAnthropicCredential :: ByteString -> Bool
validAnthropicCredential key =
  not (BS.null key) && BC.all (\c -> c >= '!' && c <= '~') key && not ("sk-or-" `BS.isPrefixOf` key)

-- | Key syntax does not attest to the account or its billing permissions.
validOpenRouterKey :: ByteString -> Bool
validOpenRouterKey key = case BS.stripPrefix "sk-or-v1-" key of
  Just digits -> BS.length digits == 64 && BC.all lowerHex digits
  Nothing -> False
  where
    lowerHex c = ('0' <= c && c <= '9') || ('a' <= c && c <= 'f')

allowedAnthropic :: Request -> Bool
allowedAnthropic (Request path query hs)
  | path == usagePath =
      null query && headers "authorization" (bearer validAnthropicCredential) ["anthropic-beta"] hs
  | Just names <- lookup path adminPaths =
      all (\(k, v) -> k `elem` names && not (validOpenRouterKey v)) query
        && headers "x-api-key" validAnthropicCredential ["anthropic-version", "anthropic-beta"] hs
  | otherwise = False

allowedOpenRouter :: Request -> Bool
allowedOpenRouter (Request path query hs) =
  path == "/api/v1/credits" && null query && headers "authorization" (bearer validOpenRouterKey) [] hs

bearer :: (ByteString -> Bool) -> ByteString -> Bool
bearer valid = maybe False valid . BS.stripPrefix "Bearer "

-- Require exactly one credential and allow only the client's metadata.
-- In particular, a caller cannot override Host or add another credential
-- under a differently cased header name.
headers :: ByteString -> (ByteString -> Bool) -> [ByteString] -> [(ByteString, ByteString)] -> Bool
headers name valid extras hs =
  case partition ((== name) . fst) [(CI.foldedCase (CI.mk k), v) | (k, v) <- hs] of
    ([(_, key)], rest) -> valid key && all metadata rest && namesUnique rest
    _ -> False
  where
    namesUnique pairs = let names = map fst pairs in names == nub names
    metadata ("accept", value) = value == "application/json"
    metadata ("user-agent", value) = case BS.stripPrefix "nokori-meter/" value of
      Just version -> not (BS.null version) && BC.all (\c -> c == '.' || ('0' <= c && c <= '9')) version
      Nothing -> False
    metadata (k, v) = k `elem` extras && validAnthropicCredential v

-- | Load the trusted certificates chosen by 'chooseTrust'. A chosen source
-- that yields no certificate fails closed.
loadTrust :: (String -> IO (Maybe String)) -> IO (Either HttpFailure CertificateStore)
loadTrust lookupVar = do
  sslCertFile <- lookupVar "SSL_CERT_FILE"
  bundle <- lookupVar "NOKORI_CA_BUNDLE"
  existing <- filterM doesFileExist systemBundles
  let vars v = case v of
        "SSL_CERT_FILE" -> sslCertFile
        "NOKORI_CA_BUNDLE" -> bundle
        _ -> Nothing
  case chooseTrust vars existing of
    TrustNone -> pure (Left HttpTrustUnavailable)
    TrustFile _ file -> do
      r <- trySync (readCertificateStore file)
      pure $ case r of
        Right (Just store) | not (null (listCertificates store)) -> Right store
        _ -> Left HttpTrustUnavailable

-- | The production client: @https://api.anthropic.com@ with the given trust.
newHttp :: HttpLimits -> Either HttpFailure CertificateStore -> IO Http
newHttp limits trust = newHttpFor limits anthropic (either (const Nothing) Just trust)

-- | The production OpenRouter client uses a separate TLS manager.
newOpenRouterHttp :: HttpLimits -> Either HttpFailure CertificateStore -> IO Http
newOpenRouterHttp limits trust = newHttpForOpenRouter limits openRouter (either (const Nothing) Just trust)

-- | A test may replace an origin with a loopback listener. The client
-- retains its own request policy even on loopback.
newHttpFor, newHttpForOpenRouter :: HttpLimits -> Endpoint -> Maybe CertificateStore -> IO Http
newHttpFor = client anthropic allowedAnthropic
newHttpForOpenRouter = client openRouter allowedOpenRouter

client :: Endpoint -> (Request -> Bool) -> HttpLimits -> Endpoint -> Maybe CertificateStore -> IO Http
client origin allowed limits ep store
  | ep /= origin && endpointHost ep `notElem` ["localhost", "127.0.0.1"] =
      pure (Http (\_ -> pure (Left HttpRefused)))
  | endpointTls ep, Nothing <- store = pure (Http (\_ -> pure (Left HttpTrustUnavailable)))
  | otherwise = do
      let timeoutSetting = H.responseTimeoutMicro (micros (httpSeconds limits))
          base = case store of
            Just s | endpointTls ep ->
              let params =
                    (TLS.defaultParamsClient (endpointHost ep) "")
                      { TLS.clientShared = TLS.defaultShared {TLS.sharedCAStore = s}
                      , TLS.clientSupported = TLS.defaultSupported
                      }
              in HT.mkManagerSettingsContext (Just (ConnectionContext s)) (NC.TLSSettings params) Nothing
            _ -> H.defaultManagerSettings
          settings = H.managerSetProxy H.noProxy base {H.managerResponseTimeout = timeoutSetting}
      manager <- H.newManager settings
      pure (Http (get manager))
  where
    get manager req
      | not (allowed req) = pure (Left HttpRefused)
      | otherwise = do
          let hreq =
                H.defaultRequest
                  { H.secure = endpointTls ep
                  , H.host = BC.pack (endpointHost ep)
                  , H.port = endpointPort ep
                  , H.method = "GET"
                  , H.path = requestPath req
                  , H.queryString = renderSimpleQuery True (requestQuery req)
                  , H.requestHeaders = [(CI.mk k, v) | (k, v) <- requestHeaders req]
                  , H.redirectCount = 0
                  , H.checkResponse = \_ _ -> pure ()
                  , H.proxy = Nothing
                  }
          r <- timeout (micros (httpSeconds limits)) (trySync (H.withResponse hreq manager readBody))
          pure $ case r of
            Nothing -> Left HttpTimeout
            Just (Right result) -> result
            Just (Left e) -> Left (classify e)
    readBody resp = do
      let status = statusCode (H.responseStatus resp)
          loop acc n = do
            chunk <- H.brRead (H.responseBody resp)
            if BS.null chunk
              then pure (Right (Response status (BS.concat (reverse acc))))
              else
                if n + BS.length chunk > httpMaxBody limits
                  then pure (Left HttpTooLarge)
                  else loop (chunk : acc) (n + BS.length chunk)
      loop [] 0
    classify e = case fromException e of
      Just (H.HttpExceptionRequest _ content) -> case content of
        H.ResponseTimeout -> HttpTimeout
        H.ConnectionTimeout -> HttpTimeout
        _ -> HttpNetwork
      Just (H.InvalidUrlException _ _) -> HttpRefused
      Nothing -> HttpNetwork

-- | Catch synchronous exceptions only; asynchronous ones (a deadline,
-- Ctrl-C) pass.
trySync :: IO a -> IO (Either SomeException a)
trySync action = do
  r <- try action
  case r of
    Left e | Just (_ :: SomeAsyncException) <- fromException e -> throwIO e
    _ -> pure r

micros :: Double -> Int
micros s = max 0 (round (s * 1000000))
