-- | The key selects the account. There is no separate organization or
-- workspace selector and no need to probe the key's privileges.
module Nokori.Provider.OpenRouter (openRouterJob) where

import Data.ByteString (ByteString)
import qualified Data.Text.Encoding as TE
import Data.Time (UTCTime)

import Nokori.Coordinator (Job (..), sessionTtl)
import Nokori.Fingerprint (fingerprint)
import Nokori.Model
import Nokori.Money (usdBalance)
import Nokori.Provider.Http (httpOutcome)
import Nokori.Provider.OpenRouterJson (parseBalance)
import Nokori.Seam.Http
import Nokori.Version (versionText)

-- | Bind the request and its cache identity to the same validated bytes.
openRouterJob :: IO Http -> IO UTCTime -> ByteString -> Job
openRouterJob client clock key
  | not (validOpenRouterKey key) =
      Job SourceOpenRouterCredits sessionTtl (pure Nothing) (pure (NotContactable ReasonOpenRouterKeyInvalid))
  | otherwise = Job SourceOpenRouterCredits sessionTtl (pure (Just identity)) fetch
  where
    identity = fingerprint ["openrouter-credits-1", key]
    request =
      Request "/api/v1/credits" []
        [ ("authorization", "Bearer " <> key)
        , ("accept", "application/json")
        , ("user-agent", "nokori-meter/" <> TE.encodeUtf8 versionText)
        ]
    fetch = do
      http <- client
      response <- httpGet http request
      now <- clock
      pure $ case response of
        Left failure -> httpOutcome failure
        Right (Response status bytes)
          | status == 200 -> case parseBalance bytes >>= usdBalance of
              Nothing -> Failed FailError ReasonProtocolError
              Just amount ->
                Answered (Snapshot now [(OpenRouterAvailableCredits, Reported (ValueBalance amount))] Nothing [] 0)
          | status == 401 || status == 403 -> Failed FailAuth ReasonOpenRouterKeyRejected
          | status == 429 -> Failed FailUnavailable ReasonRateLimited
          | status >= 500 && status <= 599 -> Failed FailError (ReasonServerError status)
          | otherwise -> Failed FailError (ReasonHttpStatus status)
