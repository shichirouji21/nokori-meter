-- | The real HTTP seam against loopback servers, plain and TLS.
module Test.Http (tests, withRecordingServer, respond, loopback) where

import Control.Concurrent (forkIO, killThread, threadDelay)
import Control.Exception (SomeException, bracket, finally, try)
import Control.Monad (forever, void)
import qualified Data.ByteString as BS
import qualified Data.ByteString.Char8 as BC
import Data.IORef
import Data.X509.CertificateStore (CertificateStore, listCertificates, readCertificateStore)
import GHC.Clock (getMonotonicTime)
import Network.Socket
import qualified Network.Socket.ByteString as NSB
import qualified Network.TLS as TLS
import System.Environment (lookupEnv, setEnv, unsetEnv)
import System.FilePath ((</>))
import System.IO.Temp (withSystemTempDirectory)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, assertFailure, testCase, (@?=))

import Nokori.Seam.Http
import Nokori.Trust

tests :: TestTree
tests =
  testGroup
    "HTTP seam"
    [ testGroup "trust source" trustTests
    , testGroup "plain loopback" plainTests
    , testGroup "origin binding" originTests
    , testGroup "OpenRouter" routerTests
    , testGroup "TLS loopback" tlsTests
    ]

-- ---------------------------------------------------------------------------
-- Trust selection

trustTests :: [TestTree]
trustTests =
  [ testCase "SSL_CERT_FILE first" $
      chooseTrust (env [("SSL_CERT_FILE", "/a"), ("NOKORI_CA_BUNDLE", "/b")]) systemBundles @?= TrustFile FromSslCertFile "/a"
  , testCase "NOKORI_CA_BUNDLE when SSL_CERT_FILE is unset" $
      chooseTrust (env [("NOKORI_CA_BUNDLE", "/b")]) systemBundles @?= TrustFile FromNokoriBundle "/b"
  , testCase "an empty SSL_CERT_FILE counts as unset" $
      chooseTrust (env [("SSL_CERT_FILE", ""), ("NOKORI_CA_BUNDLE", "/b")]) [] @?= TrustFile FromNokoriBundle "/b"
  , testCase "an empty NOKORI_CA_BUNDLE counts as unset" $
      chooseTrust (env [("NOKORI_CA_BUNDLE", "")]) ["/etc/ssl/certs/ca-certificates.crt"]
        @?= TrustFile FromSystemBundle "/etc/ssl/certs/ca-certificates.crt"
  , testCase "the first existing system bundle, in the documented order" $
      chooseTrust (env []) ["/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/certs/ca-certificates.crt"]
        @?= TrustFile FromSystemBundle "/etc/ssl/certs/ca-certificates.crt"
  , testCase "macOS bundle" $ chooseTrust (env []) ["/etc/ssl/cert.pem"] @?= TrustFile FromSystemBundle "/etc/ssl/cert.pem"
  , testCase "nothing" $ chooseTrust (env []) [] @?= TrustNone
  , testCase "SSL_CERT_DIR is not read" $ chooseTrust (env [("SSL_CERT_DIR", "/d")]) [] @?= TrustNone
  , testCase "a set file with certificates loads" $ do
      r <- loadTrust (lookupIn [("SSL_CERT_FILE", "test/fixtures/tls/ca.pem")])
      either (\e -> assertFailure (show e)) (\s -> length (listCertificates s) @?= 1) r
  , testCase "a set SSL_CERT_FILE that does not exist fails closed" $ do
      r <- loadTrust (lookupIn [("SSL_CERT_FILE", "/nonexistent/nokori.pem"), ("NOKORI_CA_BUNDLE", "test/fixtures/tls/ca.pem")])
      either (@?= HttpTrustUnavailable) (const (assertFailure "loaded")) r
  , testCase "a set NOKORI_CA_BUNDLE without certificates fails closed" $ withSystemTempDirectory "trust" $ \d -> do
      writeFile (d </> "empty.pem") "not a certificate\n"
      r <- loadTrust (lookupIn [("NOKORI_CA_BUNDLE", d </> "empty.pem")])
      either (@?= HttpTrustUnavailable) (const (assertFailure "loaded")) r
  , testCase "a TLS endpoint without trust refuses without connecting" $ withPlainServer (respond 200 "") $ \port count -> do
      http <- newHttpFor defaultHttpLimits (Endpoint True "localhost" port) Nothing
      r <- httpGet http usage
      r @?= Left HttpTrustUnavailable
      readIORef count >>= (@?= 0)
  ]
  where
    env kvs v = lookup v kvs
    lookupIn kvs v = pure (lookup v kvs)

-- | Set (Just) or unset (Nothing) variables for the action, then restore.
-- Only for what reads the process environment itself (the library's
-- certificate loader, proxy settings); the suite runs on one thread.
withEnvVars :: [(String, Maybe String)] -> IO a -> IO a
withEnvVars kvs action = do
  old <- mapM (\(k, _) -> (,) k <$> lookupEnv k) kvs
  let apply = mapM_ (\(k, v) -> maybe (unsetEnv k) (setEnv k) v)
  apply kvs
  action `finally` apply old

-- ---------------------------------------------------------------------------
-- Plain loopback

usage :: Request
usage = Request "/api/oauth/usage" [] [("authorization", "Bearer CANARY-TOKEN"), ("anthropic-beta", "oauth-2025-04-20")]

routerKey :: BS.ByteString
routerKey = "sk-or-v1-" <> BC.replicate 64 'a'

credits :: Request
credits = Request "/api/v1/credits" [] [("authorization", "Bearer " <> routerKey), ("accept", "application/json")]

originTests :: [TestTree]
originTests =
  [ testCase "ordinary Anthropic ids, cursors and tokens containing task-or- pass unchanged" $
      withRecordingServer (respond 200 "{}") $ \port count reqs -> do
        http <- newHttpFor defaultHttpLimits (loopback port) Nothing
        let paths = [("/v1/organizations/spend_limits/effective","user_ids[]","user_ids%5B%5D"),
                     ("/v1/organizations/analytics/cost","actor_ids[]","actor_ids%5B%5D")]
            request (path,field,_) =
              Request path [(field,"user_task-or-member"),("page","task-or-page")] [("x-api-key","sk-ant-admin01-task-or-token")]
        mapM (httpGet http . request) paths >>= (@?= replicate 2 (Right (Response 200 "{}")))
        readIORef count >>= (@?= 2)
        received <- readIORef reqs
        let check ((path,_,field),raw) =
              ("GET " <> path <> "?" <> field <> "=user_task-or-member&page=task-or-page HTTP") `BS.isPrefixOf` raw
                && "x-api-key: sk-ant-admin01-task-or-token\r\n" `BS.isInfixOf` raw
        assertBool "exact query and credential" (all check (zip paths received))
  , testCase "Anthropic refuses OpenRouter credentials on every path before connecting" $
      withPlainServer (respond 200 "") $ \port count -> do
        http <- newHttpFor defaultHttpLimits (loopback port) Nothing
        let wrong =
              [ usage {requestHeaders = requestHeaders credits}
              , Request "/v1/organizations/spend_limits/effective" [] [("x-api-key", routerKey)]
              , Request "/v1/organizations/analytics/cost" [] [("X-Api-Key", routerKey)]
              ]
        mapM (httpGet http) wrong >>= (@?= replicate (length wrong) (Left HttpRefused))
        readIORef count >>= (@?= 0)
  , testCase "Anthropic refuses foreign paths, credential swaps and extra headers" $
      withPlainServer (respond 200 "") $ \port count -> do
        http <- newHttpFor defaultHttpLimits (loopback port) Nothing
        let bad =
              [ credits
              , usage {requestHeaders = [("x-api-key", "K")]}
              , usage {requestPath = "/v1/organizations/analytics/cost"}
              , usage {requestQuery = [("token", "K")]}
              , usage {requestHeaders = [("authorization", "Bearer K\r\nX-Injected: value")]}
              , usage {requestHeaders = ("Authorization", "Bearer K") : requestHeaders usage}
              , usage {requestHeaders = ("Host", "other") : requestHeaders usage}
              , usage {requestHeaders = ("x-api-key", "K") : requestHeaders usage}
              , usage {requestHeaders = [("authorization", "Bearer K"), ("anthropic-beta", routerKey)]}
              , Request "/v1/organizations/analytics/cost" [("page", routerKey)] [("x-api-key", "K")]
              , Request "/v1/organizations/analytics/cost" [("api_key", "K")] [("x-api-key", "K")]
              ]
        mapM (httpGet http) bad >>= (@?= replicate (length bad) (Left HttpRefused))
        readIORef count >>= (@?= 0)
  ]

routerTests :: [TestTree]
routerTests =
  [ testCase "the production endpoint uses TLS on port 443" $
      openRouter @?= Endpoint True "openrouter.ai" 443
  , testCase "only the credits GET carries the key, in one bearer header" $
      withRecordingServer (respond 200 "{}") $ \port count reqs -> do
        http <- newHttpForOpenRouter defaultHttpLimits (loopback port) Nothing
        httpGet http credits >>= (@?= Right (Response 200 "{}"))
        readIORef count >>= (@?= 1)
        [req] <- readIORef reqs
        let sent = [l | l <- BC.lines req, routerKey `BS.isInfixOf` l]
        take 1 (BC.lines req) @?= ["GET /api/v1/credits HTTP/1.1\r"]
        assertBool "one bearer" (sent == ["authorization: Bearer " <> routerKey <> "\r"])
        assertBool "key absent from Show" (not (routerKey `BS.isInfixOf` BC.pack (show credits)))
  , testCase "paths, queries, credential kinds and headers are bound to the origin" $
      withPlainServer (respond 200 "") $ \port count -> do
        http <- newHttpForOpenRouter defaultHttpLimits (loopback port) Nothing
        let extra h = credits {requestHeaders = h : requestHeaders credits}
            bad =
              [ usage
              , credits {requestPath = "/api/v1/key"}
              , credits {requestPath = "/api/v1/credits?x=y"}
              , credits {requestQuery = [("scope", "other")]}
              , credits {requestHeaders = []}
              , credits {requestHeaders = [("x-api-key", routerKey)]}
              , credits {requestHeaders = [("authorization", "Bearer sk-ant-oat01-CANARY")]}
              , credits {requestHeaders = [("authorization", "Bearer " <> routerKey <> "\n")]}
              , extra ("Authorization", "Bearer " <> routerKey)
              , extra ("X-API-Key", "sk-ant-admin01-CANARY")
              , extra ("hOsT", "other")
              , extra ("user-agent", "nokori-meter/1\r\nAuthorization: K")
              , extra ("anthropic-beta", "oauth-2025-04-20")
              ] <> [credits {requestPath = p} | p <- allowedPaths]
        mapM (httpGet http) bad >>= (@?= replicate (length bad) (Left HttpRefused))
        readIORef count >>= (@?= 0)
  , testCase "only the documented key spelling is accepted" $ do
      validOpenRouterKey ("sk-or-v1-" <> BC.replicate 60 '0' <> "9af0") @?= True
      let short = BS.init routerKey
      assertBool "invalid credential accepted" $
        not (any validOpenRouterKey ["", short, routerKey <> "a", "sk-or-mgmt-" <> BC.replicate 64 'a', short <> "A", short <> "g", short <> "\xff", short <> " "])
  , testCase "a redirect cannot send the bearer to another listener" $
      withPlainServer (respond 200 "") $ \other target ->
        withPlainServer (redirectTo other) $ \port count -> do
          http <- newHttpForOpenRouter defaultHttpLimits (loopback port) Nothing
          result <- httpGet http credits
          fmap responseStatus result @?= Right 302
          (,) <$> readIORef count <*> readIORef target >>= (@?= (1, 0))
  , testCase "OpenRouter bypasses environment proxies" $
      withPlainServer (respond 200 "proxy") $ \proxyPort proxyCount ->
        withPlainServer (respond 200 "direct") $ \port count -> do
          let proxy = Just ("http://127.0.0.1:" <> show proxyPort)
          withEnvVars [("http_proxy", proxy), ("HTTP_PROXY", proxy), ("no_proxy", Nothing), ("NO_PROXY", Nothing)] $ do
            http <- newHttpForOpenRouter defaultHttpLimits (loopback port) Nothing
            httpGet http credits >>= (@?= Right (Response 200 "direct"))
            (,) <$> readIORef proxyCount <*> readIORef count >>= (@?= (0, 1))
  , testCase "the default 1 MiB body limit applies" $
      withPlainServer (respond 200 (BC.replicate 1048577 'x')) $ \port _ -> do
        http <- newHttpForOpenRouter defaultHttpLimits (loopback port) Nothing
        httpGet http credits >>= (@?= Left HttpTooLarge)
  , testCase "a stalled response times out" $
      withPlainServer (\_ -> threadDelay 500000 >> pure "") $ \port _ -> do
        http <- newHttpForOpenRouter defaultHttpLimits {httpSeconds = 0.1} (loopback port) Nothing
        httpGet http credits >>= (@?= Left HttpTimeout)
  , testCase "missing trust refuses before connecting" $
      withPlainServer (respond 200 "") $ \port count -> do
        http <- newHttpForOpenRouter defaultHttpLimits (Endpoint True "localhost" port) Nothing
        httpGet http credits >>= (@?= Left HttpTrustUnavailable)
        readIORef count >>= (@?= 0)
  , testCase "TLS verifies the certificate chain and name" $ do
      store <- testStore
      let check name expected n = withTlsServer (fx (name <> ".pem")) (fx (name <> ".key")) $ \port served -> do
            http <- newHttpForOpenRouter defaultHttpLimits (Endpoint True "localhost" port) (Just store)
            httpGet http credits >>= (@?= expected)
            readIORef served >>= (@?= n)
      check "localhost" (Right (Response 200 "ok")) 1
      check "wrong-name" (Left HttpNetwork) 0
      check "untrusted" (Left HttpNetwork) 0
  ]
  where
    fx f = "test/fixtures/tls" </> f
    redirectTo port _ =
      pure ("HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:" <> BC.pack (show port)
            <> "/\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

respond :: Int -> BS.ByteString -> BS.ByteString -> IO BS.ByteString
respond status body _ =
  pure ("HTTP/1.1 " <> BC.pack (show status) <> " X\r\nContent-Length: " <> BC.pack (show (BS.length body)) <> "\r\nConnection: close\r\n\r\n" <> body)

-- | A loopback server on 127.0.0.1: answers each connection with the
-- handler's bytes and counts the connections.
withPlainServer :: (BS.ByteString -> IO BS.ByteString) -> (Int -> IORef Int -> IO a) -> IO a
withPlainServer handler act = withRecordingServer handler (\port count _ -> act port count)

withRecordingServer :: (BS.ByteString -> IO BS.ByteString) -> (Int -> IORef Int -> IORef [BS.ByteString] -> IO a) -> IO a
withRecordingServer handler act = do
  count <- newIORef 0
  requests <- newIORef []
  bracket listener close $ \sock -> do
    port <- fromIntegral <$> socketPort sock
    t <- forkIO . forever $ do
      (conn, _) <- accept sock
      atomicModifyIORef' count (\n -> (n + 1, ()))
      void . forkIO $ do
        req <- readRequest conn
        atomicModifyIORef' requests (\rs -> (rs <> [req], ()))
        resp <- handler req
        void (try (NSB.sendAll conn resp) :: IO (Either SomeException ()))
        threadDelay 50000
        close conn
    act port count requests `finally` killThread t
  where
    listener = do
      sock <- socket AF_INET Stream defaultProtocol
      setSocketOption sock ReuseAddr 1
      bind sock (SockAddrInet 0 (tupleToHostAddress (127, 0, 0, 1)))
      listen sock 16
      pure sock

readRequest :: Socket -> IO BS.ByteString
readRequest conn = go ""
  where
    go acc
      | "\r\n\r\n" `BS.isInfixOf` acc || BS.length acc > 65536 = pure acc
      | otherwise = do
          chunk <- NSB.recv conn 4096
          if BS.null chunk then pure acc else go (acc <> chunk)

loopback :: Int -> Endpoint
loopback = Endpoint False "127.0.0.1"

plainTests :: [TestTree]
plainTests =
  [ testCase "the Anthropic paths are exactly the three planned GETs" $
      allowedPaths @?= ["/api/oauth/usage", "/v1/organizations/spend_limits/effective", "/v1/organizations/analytics/cost"]
  , testCase "the production endpoint: TLS to api.anthropic.com, port 443" $
      anthropic @?= Endpoint True "api.anthropic.com" 443
  , testCase "a GET with its path, query and headers" $ withRecordingServer (respond 200 "{\"ok\":1}") $ \port _ reqs -> do
      http <- newHttpFor defaultHttpLimits (loopback port) Nothing
      r <- httpGet http (Request "/v1/organizations/analytics/cost" [("starting_at", "2026-12-01T00:00:00Z"), ("group_by[]", "actor")] [("x-api-key", "K")])
      r @?= Right (Response 200 "{\"ok\":1}")
      [req] <- readIORef reqs
      take 1 (BC.lines req) @?= ["GET /v1/organizations/analytics/cost?starting_at=2026-12-01T00%3A00%3A00Z&group_by%5B%5D=actor HTTP/1.1\r"]
      assertBool "header sent" ("x-api-key: K" `BS.isInfixOf` req)
  , testCase "a path outside the allowed set is refused before any connection" $ withPlainServer (respond 200 "") $ \port count -> do
      http <- newHttpFor defaultHttpLimits (loopback port) Nothing
      rs <- mapM (httpGet http . (\p -> usage {requestPath = p})) ["/v1/messages", "//evil.example/api/oauth/usage", "/api/oauth/usage/../../v1/messages", ""]
      rs @?= replicate 4 (Left HttpRefused)
      readIORef count >>= (@?= 0)
  , testCase "a redirect is not followed" $ withPlainServer redirect $ \port count -> do
      http <- newHttpFor defaultHttpLimits (loopback port) Nothing
      r <- httpGet http usage
      fmap responseStatus r @?= Right 302
      readIORef count >>= (@?= 1)
  , testCase "a body beyond the bound is HttpTooLarge" $ withPlainServer (respond 200 (BC.replicate 5000 'x')) $ \port _ -> do
      http <- newHttpFor defaultHttpLimits {httpMaxBody = 1000} (loopback port) Nothing
      r <- httpGet http usage
      r @?= Left HttpTooLarge
  , testCase "a body at the bound is accepted" $ withPlainServer (respond 200 (BC.replicate 1000 'x')) $ \port _ -> do
      http <- newHttpFor defaultHttpLimits {httpMaxBody = 1000} (loopback port) Nothing
      r <- httpGet http usage
      fmap (BS.length . responseBody) r @?= Right 1000
  , testCase "a server that does not answer is cut at the deadline" $ withPlainServer (\_ -> threadDelay 10000000 >> pure "") $ \port _ -> do
      http <- newHttpFor defaultHttpLimits {httpSeconds = 0.5} (loopback port) Nothing
      t0 <- getMonotonicTime
      r <- httpGet http usage
      t1 <- getMonotonicTime
      r @?= Left HttpTimeout
      assertBool ("elapsed " <> show (t1 - t0)) (t1 - t0 >= 0.5 && t1 - t0 < 1.5)
  , testCase "a refused connection is HttpNetwork" $ do
      port <- bracket (socket AF_INET Stream defaultProtocol) close $ \s -> do
        bind s (SockAddrInet 0 (tupleToHostAddress (127, 0, 0, 1)))
        fromIntegral <$> socketPort s
      http <- newHttpFor defaultHttpLimits (loopback port) Nothing
      r <- httpGet http usage
      r @?= Left HttpNetwork
  , testCase "environment proxies are ignored" $ withPlainServer (respond 200 "") $ \proxyPort proxyCount ->
      withPlainServer (respond 200 "direct") $ \port count -> do
        let proxyUrl = Just ("http://127.0.0.1:" <> show proxyPort)
        withEnvVars [("http_proxy", proxyUrl), ("HTTP_PROXY", proxyUrl), ("https_proxy", proxyUrl), ("HTTPS_PROXY", proxyUrl), ("no_proxy", Nothing), ("NO_PROXY", Nothing)] $ do
          http <- newHttpFor defaultHttpLimits (loopback port) Nothing
          r <- httpGet http usage
          r @?= Right (Response 200 "direct")
          (,) <$> readIORef proxyCount <*> readIORef count >>= (@?= (0, 1))
  ]
  where
    redirect _ = pure "HTTP/1.1 302 Found\r\nLocation: http://evil.example/api/oauth/usage\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"

-- ---------------------------------------------------------------------------
-- TLS loopback

-- | A TLS server on 127.0.0.1 presenting the given certificate; counts the
-- requests it received after a completed handshake.
withTlsServer :: FilePath -> FilePath -> (Int -> IORef Int -> IO a) -> IO a
withTlsServer certFile keyFile act = do
  cred <- TLS.credentialLoadX509 certFile keyFile >>= either (assertFailure . show) pure
  served <- newIORef 0
  let params =
        TLS.defaultParamsServer
          { TLS.serverShared = TLS.defaultShared {TLS.sharedCredentials = TLS.Credentials [cred]}
          , TLS.serverSupported = TLS.defaultSupported
          }
  bracket listener close $ \sock -> do
    port <- fromIntegral <$> socketPort sock
    t <- forkIO . forever $ do
      (conn, _) <- accept sock
      void . forkIO $ do
        r <- try $ do
          ctx <- TLS.contextNew conn params
          TLS.handshake ctx
          _ <- TLS.recvData ctx
          atomicModifyIORef' served (\n -> (n + 1, ()))
          TLS.sendData ctx "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
          TLS.bye ctx
        let _ = r :: Either SomeException ()
        close conn
    act port served `finally` killThread t
  where
    listener = do
      sock <- socket AF_INET Stream defaultProtocol
      setSocketOption sock ReuseAddr 1
      bind sock (SockAddrInet 0 (tupleToHostAddress (127, 0, 0, 1)))
      listen sock 16
      pure sock

testStore :: IO CertificateStore
testStore = readCertificateStore "test/fixtures/tls/ca.pem" >>= maybe (assertFailure "no CA") pure

tlsTests :: [TestTree]
tlsTests =
  [ testCase "the right chain and name are accepted" $ withTlsServer (fx "localhost.pem") (fx "localhost.key") $ \port served -> do
      store <- testStore
      http <- newHttpFor defaultHttpLimits (Endpoint True "localhost" port) (Just store)
      r <- httpGet http usage
      r @?= Right (Response 200 "ok")
      readIORef served >>= (@?= 1)
  , testCase "an untrusted chain is rejected" $ withTlsServer (fx "untrusted.pem") (fx "untrusted.key") $ \port served -> do
      store <- testStore
      http <- newHttpFor defaultHttpLimits (Endpoint True "localhost" port) (Just store)
      r <- httpGet http usage
      r @?= Left HttpNetwork
      readIORef served >>= (@?= 0)
  , testCase "environment proxies are ignored for a TLS endpoint too" $ withPlainServer (respond 200 "") $ \proxyPort proxyCount ->
      withTlsServer (fx "localhost.pem") (fx "localhost.key") $ \port served -> do
        let proxyUrl = Just ("http://127.0.0.1:" <> show proxyPort)
        withEnvVars [("http_proxy", proxyUrl), ("HTTP_PROXY", proxyUrl), ("https_proxy", proxyUrl), ("HTTPS_PROXY", proxyUrl), ("ALL_PROXY", proxyUrl), ("all_proxy", proxyUrl), ("no_proxy", Nothing), ("NO_PROXY", Nothing)] $ do
          store <- testStore
          http <- newHttpFor defaultHttpLimits (Endpoint True "localhost" port) (Just store)
          r <- httpGet http usage
          r @?= Right (Response 200 "ok")
          (,) <$> readIORef proxyCount <*> readIORef served >>= (@?= (0, 1))
  , testCase "a certificate for another name is rejected" $ withTlsServer (fx "wrong-name.pem") (fx "wrong-name.key") $ \port served -> do
      store <- testStore
      http <- newHttpFor defaultHttpLimits (Endpoint True "localhost" port) (Just store)
      r <- httpGet http usage
      r @?= Left HttpNetwork
      readIORef served >>= (@?= 0)
  , testCase "the system bundle does not trust the test CA (control)" $ withTlsServer (fx "localhost.pem") (fx "localhost.key") $ \port served -> do
      other <- readCertificateStore (fx "other-ca.pem") >>= maybe (assertFailure "no CA") pure
      http <- newHttpFor defaultHttpLimits (Endpoint True "localhost" port) (Just other)
      r <- httpGet http usage
      r @?= Left HttpNetwork
      readIORef served >>= (@?= 0)
  ]
  where
    fx f = "test/fixtures/tls" </> f
