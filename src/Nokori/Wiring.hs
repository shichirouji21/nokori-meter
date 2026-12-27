-- | The real provider access: the seams wired together under one global
-- deadline, with the cache.
module Nokori.Wiring
  ( globalDeadline
  , realFetch
  , wiredFetch
  , httpClients
  ) where

import Control.Concurrent.MVar (modifyMVar, newMVar)
import Data.Time (getCurrentTime)
import System.Environment (getEnvironment)
import System.Info (os)

import Nokori.App (Fetch)
import Nokori.Cache (cacheDirectory, realCacheFiles)
import Nokori.Coordinator (Job, runJobs)
import Nokori.Seam.Files (realFiles)
import Nokori.Seam.Http (Http, defaultHttpLimits, loadTrust, newHttp, newOpenRouterHttp)
import Nokori.Seam.Process (Processes, Registry, defaultStopTimes, realProcesses, stopAll)
import Nokori.Sources

-- | Seconds from the program's start until every source is cut; output
-- and exit follow within the kill grace.
globalDeadline :: Double
globalDeadline = 20

-- | Run the requested providers' sources until the deadline (an instant of
-- the monotonic clock), then stop every child still running.
realFetch :: Double -> Registry -> Fetch
realFetch deadline registry cfg noCache providers = do
  environment <- getEnvironment
  wiredFetch (realProcesses registry defaultStopTimes) environment deadline registry cfg noCache providers

-- | The same with the process seam and the environment given: the
-- processes must be registered in the registry, which is closed and swept
-- once the deadline has passed or every source has answered.
wiredFetch :: Processes -> [(String, String)] -> Double -> Registry -> Fetch
wiredFetch processes environment deadline registry cfg noCache providers = do
  let env v = lookup v environment
      trust = loadTrust (pure . env)
  (http, router) <- httpClients (trust >>= newHttp defaultHttpLimits) (trust >>= newOpenRouterHttp defaultHttpLimits)
  let seams =
        Seams
          { seamsProcesses = processes
          , seamsFiles = realFiles
          , seamsHttp = http
          , seamsOpenRouterHttp = router
          , seamsEnv = env
          , seamsClock = getCurrentTime
          , seamsDarwin = os == "darwin"
          }
      cache = if noCache then Nothing else realCacheFiles <$> cacheDirectory (env "XDG_CACHE_HOME") (env "HOME")
  jobs <- buildJobs seams cfg providers
  runs <- runJobs getCurrentTime cache deadline (concatMap snd jobs)
  stopAll defaultStopTimes registry
  pure (regroup jobs runs)
  where
    regroup :: [(a, [Job])] -> [b] -> [(a, [b])]
    regroup [] _ = []
    regroup ((p, js) : rest) rs = let (mine, others) = splitAt (length js) rs in (p, mine) : regroup rest others

-- | A separate lazy manager for each origin, shared only within this
-- invocation. A cache hit or an excluded source never initializes it.
httpClients :: IO Http -> IO Http -> IO (IO Http, IO Http)
httpClients anthropic router = (,) <$> once anthropic <*> once router
  where
    once create = do
      slot <- newMVar Nothing
      pure $ modifyMVar slot $ \case
        Just h -> pure (Just h, h)
        Nothing -> do
          h <- create
          pure (Just h, h)
