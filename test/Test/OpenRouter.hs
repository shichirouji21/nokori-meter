-- | Selection, identity, transport and presentation together, using only
-- synthetic credentials, local cache files and loopback HTTP.
module Test.OpenRouter (tests) where

import Control.Monad (forM_, void, when)
import qualified Data.ByteString as BS
import qualified Data.ByteString.Char8 as BC
import Data.IORef
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.Time (addUTCTime)
import GHC.Clock (getMonotonicTime)
import System.Directory (listDirectory)
import System.FilePath ((</>))
import System.IO.Temp (withSystemTempDirectory)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, assertFailure, testCase, (@?=))

import Nokori.Cache
import Nokori.Config
import Nokori.Coordinator
import Nokori.Model
import Nokori.Money (balanceDecimal)
import Nokori.Provider.OpenRouter (openRouterJob)
import Nokori.Render.Common (RenderEnv (..))
import Nokori.Render.Debug (renderDebug)
import Nokori.Render.Human (renderCompact, renderHuman)
import Nokori.Render.Json (renderJson)
import Nokori.Render.Statusline (renderStatusline)
import Nokori.Seam.Files (Files (..), FileRead (..))
import Nokori.Seam.Http
import Nokori.Seam.Process (Processes (..), Failure (..))
import Nokori.Select (assembleReport, exitCodeFor)
import Nokori.Sources
import Nokori.Version (versionText)
import Nokori.Wiring (httpClients)
import Test.Http (loopback, respond, withRecordingServer)
import Test.Support (at, renderEnv, answeredFrom, window, snapshot, sourceRun, sessionSpend)

keyA, keyB, positive :: BS.ByteString
keyA = "sk-or-v1-" <> BC.replicate 64 'a'
keyB = "sk-or-v1-" <> BC.replicate 64 'b'
positive = "{\"data\":{\"total_credits\":100.5,\"total_usage\":25.75,\"grant_credits\":55,\"grant_usage\":20,\"limit_remaining\":2}}"

routerConfig :: T.Text
routerConfig = "[providers.openrouter]\nenabled=true\nkey_env=\"NOKORI_OPENROUTER_KEY\"\n"

config :: T.Text -> Config
config = either (error . show) id . parseConfig

-- Every unexpected effect is observable even when a worker catches exceptions.
recording :: IORef [String] -> [(String,String)] -> Seams
recording effects vars =
  let record name a = atomicModifyIORef' effects (\xs -> (name : xs, a))
      unexpected = record "http" (Http (const (pure (Left HttpNetwork))))
  in Seams
       (Processes (\_ _ -> record "capture" (Left ProgramNotFound)) (\_ _ _ -> record "process" (Left SpawnRefused)))
       (Files (\_ _ -> record "read" FileMissing) (\_ -> record "stat" Nothing))
       unexpected unexpected (\v -> lookup v vars) (pure at) True

run :: Maybe CacheFiles -> Job -> IO SourceRun
run cache job = do
  deadline <- (+5) <$> getMonotonicTime
  [result] <- runJobs (pure at) cache deadline [job]
  pure result

amount :: SourceRun -> Maybe T.Text
amount r = case runOutcome r of
  Answered (Snapshot _ [(OpenRouterAvailableCredits, Reported (ValueBalance b))] Nothing [] 0) -> Just (balanceDecimal b)
  _ -> Nothing

tests :: TestTree
tests = testGroup "OpenRouter integration"
  [ testCase "grant-only jobs never look up keys, stat files, use cache, spawn or connect" $ do
      effects <- newIORef []
      let cfg = config (routerConfig <> "[providers.codex]\nfive_hour=false\nweekly=false\napi_credits=true\n"
                    <> "[providers.claude]\nfive_hour=false\nweekly=false\nfable_weekly=false\nother_weekly=false\nspend=false\napi_credits=true\n"
                    <> "[providers.claude.billing]\nadmin_key_env=\"OTHER_KEY\"\nuser_id=\"user_1\"\n")
          seams = (recording effects []) {seamsEnv = error "no key or login lookup"}
          cache = CacheFiles (\_ -> modifyIORef' effects ("load":) >> pure Nothing) (\_ -> modifyIORef' effects ("save":))
      jobs <- buildJobs seams cfg [Codex,Claude]
      let selected = concatMap snd jobs
      map jobSource selected @?= [SourceOpenAIGrant,SourceClaudeGrant]
      runs <- mapM (run (Just cache)) selected
      map runOutcome runs @?= map NotContactable [ReasonOpenAIGrantUnavailable, ReasonClaudeGrantUnavailable]
      readIORef effects >>= (@?= [])
  , testCase "mixed, pooled or missing grant evidence never becomes a grant or changes failure precedence" $ do
      let cfg = config "providers.codex.api_credits=true\nproviders.claude.api_credits=true\n"
      forM_ [(Codex,CodexApiCredits,SourceCodexAppServer,SourceOpenAIGrant,ReasonOpenAIGrantUnavailable),
             (Claude,ClaudeApiCredits,SourceClaudeSession,SourceClaudeGrant,ReasonClaudeGrantUnavailable)] $
        \(p,m,session,grant,why) -> do
          let local = sourceRun grant (NotContactable why)
              report sibling = assembleReport cfg p [sourceRun session sibling,local]
              check sibling = do
                let r = report sibling
                lookup m (reportMetrics r) @?= Just (Absent (Unavailable why))
                T.count (metricKey m) (renderJson at [r]) @?= 1
                assertBool "no grant money" ("\"balances\": []" `T.isInfixOf` renderJson at [r])
                pure r
          forM_ [Nothing,Just "free",Just "team",Just "pro"] $ \plan -> do
            -- Only unrelated positive data from the existing usage sources.
            let (metrics,notes) = case p of
                  Codex -> ([], [NoteCredits (CreditsBalance 120)])
                  _ -> ([(ClaudeSpend,Reported (ValueSpend (sessionSpend 30 LimitUnknown ScopeUnverified)))], [])
            r <- check (Answered ((snapshot metrics) {snapPlan = plan, snapNotes = notes}))
            exitCodeFor [r] @?= 0
            T.count "api-grant:-" (renderStatusline [r]) @?= 1
            forM_ [renderHuman (renderEnv False) [r], renderCompact (renderEnv False) [r]] $ \out ->
              T.count (if p == Codex then "OpenAI API grant" else "Claude API grant") out @?= 1
          failed <- check (Failed FailAuth ReasonAuthRejected)
          reportStatus failed @?= StatusAuthError
          renderStatusline [failed] @?= providerKey p <> " auth\n"
  , testCase "derived weekly slugs cannot collide with api-grant" $ do
      let cfg = config "providers.claude.api_credits=true\n"
          session = answeredFrom SourceClaudeSession (snapshot
            [(ClaudeOtherWeekly slug, window "weekly" 30 Nothing Nothing) | slug <- ["api_grant","other_api_grant","api_credits"]])
          grant = sourceRun SourceClaudeGrant (NotContactable ReasonClaudeGrantUnavailable)
      renderStatusline [assembleReport cfg Claude [session,grant]] @?=
        "claude 5h:- wk:- fable:- spend:- api-grant:- api_grant:30% other_api_grant:30% api_credits:30%\n"
  , testCase "no key, empty, wrong provider, malformed or lossy key never reaches cache or client" $ do
      effects <- newIORef []
      let cfg = config routerConfig
          cache = CacheFiles (\_ -> modifyIORef' effects ("load":) >> pure Nothing) (\_ -> modifyIORef' effects ("save":))
      forM_ [Nothing,Just "",Just "sk-ant-admin01-CANARY",Just (BC.unpack keyA <> "\r\n"),Just (BC.unpack (BS.init keyA) <> "\x0161")] $ \key -> do
        let vars = maybe [] (\s -> [("NOKORI_OPENROUTER_KEY",s)]) key
        [(OpenRouter,[j])] <- buildJobs (recording effects vars) cfg [OpenRouter]
        r <- run (Just cache) j
        runOutcome r @?= NotContactable (if maybe True null key then ReasonOpenRouterKeyMissing else ReasonOpenRouterKeyInvalid)
      readIORef effects >>= (@?= [])
  , testCase "rate limit, failure and protocol errors retain only a 429 marker" $ do
      let failure = Failed FailError ReasonProtocolError
          bad = [ "not JSON", "{}", "{\"data\":{\"total_credits\":3}}"
                , "{\"data\":{\"total_credits\":1e18446744073709551616,\"total_usage\":1}}"
                , "{\"data\":{\"total_credits\":1,\"total_usage\":1,\"total_\\u0075sage\":2}}"
                , "{\"data\":{},\"data\":{\"total_credits\":1,\"total_usage\":2}}"
                , "{\"data\":{\"total_credits\":1,\"total_usage\":2,\"currency\":\"EUR\"}}" ]
          cases = [(Right (Response 200 body), failure) | body <- bad]
               <> [(Right (Response n "CANARY"), Failed FailAuth ReasonOpenRouterKeyRejected) | n <- [401,403]]
               <> [(Right (Response 429 "CANARY"), Failed FailUnavailable ReasonRateLimited)
                  ,(Right (Response 503 "CANARY"), Failed FailError (ReasonServerError 503))
                  ,(Right (Response 302 "CANARY"), Failed FailError (ReasonHttpStatus 302))
                  ,(Left HttpTooLarge, Failed FailError ReasonResponseTooLarge)
                  ,(Left HttpTrustUnavailable, Failed FailUnavailable ReasonTlsTrustUnavailable)
                  ,(Left HttpTimeout, Failed FailUnavailable ReasonTimeout)
                  ,(Left HttpNetwork, Failed FailUnavailable ReasonNetworkError)]
      forM_ cases $ \(response,expected) -> do
        saved <- newIORef []
        let cache = CacheFiles (const (pure Nothing)) (\e -> modifyIORef' saved (entryContent e :))
            http = pure (Http (const (pure response)))
        result <- run (Just cache) (openRouterJob http (pure at) keyA)
        runOutcome result @?= expected
        readIORef saved >>= (@?= [StoredRateLimited | expected == Failed FailUnavailable ReasonRateLimited])
        let report = [assembleReport (config routerConfig) OpenRouter [result]]
        exitCodeFor report @?= 1
        assertBool "no response text or money" (all (\s -> not (s `T.isInfixOf` (renderJson at report <> renderDebug report))) ["CANARY", "sk-or-", "\"amount\""])
  , testCase "rotation invalidates both a warm answer and a 429, even in the same second" $
      withSystemTempDirectory "router" $ \dir -> do
        requests <- newIORef []
        let cache = realCacheFiles dir
            http = pure . Http $ \req -> do
              modifyIORef' requests (req:)
              pure . Right $ if lookup "authorization" (requestHeaders req) == Just ("Bearer " <> keyA)
                then Response 200 positive else Response 429 "private"
            fetch key = run (Just cache) (openRouterJob http (pure at) key)
        results <- mapM fetch [keyA,keyA,keyB,keyB,keyA]
        map amount results @?= [Just "74.75", Just "74.75", Nothing, Nothing, Just "74.75"]
        map runCache results @?= [Fresh,FromCache 0,Fresh,FromCache 0,Fresh]
        map runOutcome (take 2 (drop 2 results)) @?= replicate 2 (Failed FailUnavailable ReasonRateLimited)
        sent <- reverse <$> readIORef requests
        assertBool "bearer follows the actual key snapshot" $
          map (lookup "authorization" . requestHeaders) sent == map (Just . ("Bearer " <>)) [keyA,keyB,keyA]
        listDirectory dir >>= (@?= ["openrouter_credits.json"])
        bytes <- BS.readFile (dir </> "openrouter_credits.json")
        assertBool "no credential or raw response in cache" (all (\s -> not (s `BS.isInfixOf` bytes)) ["sk-or-", "total_usage", "grant_credits", "limit_remaining"])
  , testCase "a 429 expires, respects bypass and misses on clock reversal" $
      withSystemTempDirectory "router" $ \dir -> do
        calls <- newIORef (0 :: Int)
        let cache = realCacheFiles dir
            http = pure . Http $ \_ -> modifyIORef' calls (+1) >> pure (Right (Response 429 ""))
            fetch use t = do
              let clock = pure (addUTCTime t at)
              deadline <- (+5) <$> getMonotonicTime
              [r] <- runJobs clock use deadline [openRouterJob http clock keyA]
              pure r
        rs <- mapM (uncurry fetch) [(Just cache,0),(Nothing,10),(Just cache,45),(Just cache,46),(Just cache,44)]
        map runCache rs @?= [Fresh,Fresh,FromCache 45,Fresh,Fresh]
        map runOutcome rs @?= replicate 5 (Failed FailUnavailable ReasonRateLimited)
        readIORef calls >>= (@?= 4)
  , testCase "sub-cent signs and exact values survive cache, reversal, expiry and bypass" $
      forM_ [("1.001","1","0.001","$0.00","account"),("1","1.001","-0.001","-$0.00","deficit"),
             ("1","1","0.00","$0.00","account"),("12.345","0","12.345","$12.34","account"),("0","12.355","-12.355","-$12.36","deficit")] $
        \(credits,used,exact,human,label) -> withSystemTempDirectory "router" $ \dir -> do
          calls <- newIORef (0 :: Int)
          let cache = realCacheFiles dir
              body = "{\"data\":{\"total_credits\":" <> credits <> ",\"total_usage\":" <> used <> "}}"
              http = pure . Http $ \_ -> modifyIORef' calls (+1) >> pure (Right (Response 200 body))
              fetch use t = do
                let clock = pure (addUTCTime t at)
                deadline <- (+5) <$> getMonotonicTime
                [r] <- runJobs clock use deadline [openRouterJob http clock keyA]
                pure r
          cold <- fetch (Just cache) 0
          bypass <- fetch Nothing 10
          warm <- fetch (Just cache) 45
          expired <- fetch (Just cache) 46
          reversed <- fetch (Just cache) 44
          map runCache [cold,bypass,warm,expired,reversed] @?= [Fresh,Fresh,FromCache 45,Fresh,Fresh]
          readIORef calls >>= (@?= 4)
          forM_ [(cold,0),(warm,45)] $ \(result,age) -> do
            amount result @?= Just exact
            let report = [assembleReport (config routerConfig) OpenRouter [result]]
                env = (renderEnv False) {envNow = addUTCTime age at}
            renderStatusline report @?= "openrouter " <> label <> ":" <> T.dropWhile (== '-') human <> "\n"
            assertBool "exact JSON" (("\"amount\": \"" <> exact <> "\"") `T.isInfixOf` renderJson (envNow env) report)
            forM_ [renderHuman env report, renderCompact env report] $ \out -> do
              assertBool "signed" (human `T.isInfixOf` out)
              ("rounded" `T.isInfixOf` out) @?= (exact == "0.001" || exact == "-0.001")
              when (age == 45) (assertBool "cache age" ("45s ago" `T.isInfixOf` out))
  , testCase "two origins, separate lazy clients and cache files in either initialization order" $
      forM_ [False,True] $ \routerFirst -> do
        limits <- BS.readFile "test/fixtures/claude/spend_limits_monthly.json"
        withRecordingServer (respond 200 limits) $ \antPort _ antRequests ->
          withRecordingServer (respond 200 positive) $ \orPort _ orRequests ->
            withSystemTempDirectory "two-clients" $ \dir -> do
              effects <- newIORef []
              let cfg = config (routerConfig <> "[providers.claude]\nmode=\"enterprise\"\nfive_hour=false\nweekly=false\nfable_weekly=false\nother_weekly=false\napi_credits=true\n"
                           <> "[providers.claude.billing]\nadmin_key_env=\"ADMIN\"\nuser_id=\"user_01SYNTHETICCANARY000001\"\n")
                  vars = [("ADMIN","sk-ant-api01-CANARY"),("NOKORI_OPENROUTER_KEY",BC.unpack keyA)]
                  initialize name make port = modifyIORef' effects (name:) >> make defaultHttpLimits (loopback port) Nothing
              (ant,router) <- httpClients (initialize "ant" newHttpFor antPort) (initialize "or" newHttpForOpenRouter orPort)
              readIORef effects >>= (@?= [])
              if routerFirst then void router >> void ant else void ant >> void router
              let seams = (recording effects vars) {seamsHttp = ant, seamsOpenRouterHttp = router}
              jobs <- buildJobs seams cfg [Claude,OpenRouter]
              deadline <- (+5) <$> getMonotonicTime
              runs <- runJobs (pure at) (Just (realCacheFiles dir)) deadline (concatMap snd jobs)
              let (a,b) = splitAt 2 runs
                  reports = [assembleReport cfg Claude a, assembleReport cfg OpenRouter b]
              renderStatusline reports @?= "claude spend:$314.02/$500.00 api-grant:- | openrouter account:$74.75\n"
              readIORef effects >>= (@?= (if routerFirst then ["ant","or"] else ["or","ant"]))
              [ar] <- readIORef antRequests
              [rr] <- readIORef orRequests
              assertBool "origins" ("GET /v1/organizations/spend_limits/effective?" `BS.isPrefixOf` ar
                && "GET /api/v1/credits HTTP" `BS.isPrefixOf` rr && keyA `BS.isInfixOf` rr && "sk-ant-api01-CANARY" `BS.isInfixOf` ar
                && not (keyA `BS.isInfixOf` ar || "sk-ant-" `BS.isInfixOf` rr))
              assertBool "OpenRouter User-Agent" (("user-agent: nokori-meter/" <> TE.encodeUtf8 versionText <> "\r\n") `BS.isInfixOf` rr)
              names <- listDirectory dir
              length names @?= 2
              files <- mapM (BS.readFile . (dir </>)) names
              let outputs = map TE.encodeUtf8 [renderJson at reports, renderDebug reports, renderHuman (renderEnv False) reports, renderCompact (renderEnv False) reports]
              forM_ (files <> outputs) $ \output ->
                when (any (`BS.isInfixOf` output) ["CANARY",keyA,"sk-ant-"]) (assertFailure "secret disclosure")
  ]
