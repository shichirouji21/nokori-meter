-- | Runs the sources of a run concurrently, each isolated, under one
-- deadline, with the cache.
--
-- Each job runs in its own thread: identity fingerprint, cache lookup,
-- and on a miss the fetch and the fingerprint again. The calling thread
-- only waits until the deadline: it never waits for a job that is still
-- running, whatever that job is blocked in, so a slow or stuck source
-- cannot delay the run. A job still running at the deadline has failed
-- with the timeout reason. Entries are written only for answers (and for
-- not-applicable verdicts and the rate-limit marker) whose fingerprint was
-- the same before and after the fetch.
module Nokori.Coordinator
  ( Job (..)
  , runJobs
  , runJobsWith
  , sessionTtl
  , billingTtl
  ) where

import Control.Concurrent (forkIO)
import Control.Concurrent.MVar (newEmptyMVar, putMVar, readMVar, tryReadMVar)
import Control.Exception (SomeAsyncException, SomeException, evaluate, fromException, throwIO, try)
import Control.Monad (forM, forM_)
import Data.Text (Text)
import Data.Time (NominalDiffTime, UTCTime)
import GHC.Clock (getMonotonicTime)
import System.Timeout (timeout)

import Nokori.Cache
import Nokori.Model

-- | One source of the run.
data Job = Job
  { jobSource :: !SourceId
  , jobTtl :: !NominalDiffTime
  , jobIdentity :: IO (Maybe Text)
  -- ^ The identity fingerprint; Nothing means this source is not cached.
  , jobFetch :: IO SourceOutcome
  }

-- | 45 seconds for the Codex, Copilot and Claude session sources.
sessionTtl :: NominalDiffTime
sessionTtl = 45

-- | 15 minutes for the admin billing sources.
billingTtl :: NominalDiffTime
billingTtl = 900

-- | Run the jobs; the result has one run per job, in order. The deadline
-- is an instant of 'getMonotonicTime'.
runJobs :: IO UTCTime -> Maybe CacheFiles -> Double -> [Job] -> IO [SourceRun]
runJobs = runJobsWith getMonotonicTime (mapM_ forkIO)

-- | Supply the monotonic clock and worker launcher to exercise the same
-- completion and collection paths with a deterministic schedule.
runJobsWith :: IO Double -> ([IO ()] -> IO ()) -> IO UTCTime -> Maybe CacheFiles -> Double -> [Job] -> IO [SourceRun]
runJobsWith monotonic launch clock cache deadline jobs = do
  (vars, workers) <- fmap unzip $ forM jobs $ \j -> do
    v <- newEmptyMVar
    pure (v, worker j >>= putMVar v)
  launch workers
  -- The deadline also bounds waiting. Even after it passes, take a
  -- filled slot in case the worker finished while we waited elsewhere.
  results <- forM vars $ \v -> do
    now <- monotonic
    waited <- timeout (micros (deadline - now)) (readMVar v)
    maybe (tryReadMVar v) (pure . Just) waited
  forM_ results $ \case
    Just (_, Just entry) | Just c <- cache -> saveEntry c entry
    _ -> pure ()
  pure [maybe (timedOut j) fst r | (j, r) <- zip jobs results]
  where
    timedOut j = SourceRun (jobSource j) (Failed FailError ReasonTimeout) Fresh Nothing
    internal j = (SourceRun (jobSource j) (Failed FailError ReasonInternal) Fresh Nothing, Nothing)
    worker j = do
      r <- trySync (job j)
      -- Completion is sampled after lookup or fetch, identity recheck
      -- and entry preparation. Publication and inspection may both be
      -- delayed. A missing slot at collection still counts as a timeout.
      finished <- monotonic
      pure $ if finished < deadline then either (const (internal j)) id r else (timedOut j, Nothing)
    -- the identity is only for the cache: without one it is not computed
    identity j = case cache of
      Nothing -> pure Nothing
      Just _ -> either (const Nothing) id <$> trySync (jobIdentity j)
    job j = do
      fp <- identity j
      now <- clock
      lookedUp <- case (cache, fp) of
        (Just c, Just f) -> decide now (jobTtl j) (jobSource j) f <$> loadEntry c (jobSource j)
        _ -> pure Miss
      case lookedUp of
        Hit outcome age -> do
          _ <- evaluate (length (show outcome))
          pure (SourceRun (jobSource j) outcome (FromCache age) Nothing, Nothing)
        Miss -> do
          t0 <- monotonic
          fetched <- trySync (jobFetch j >>= \o -> evaluate (length (show o)) >> pure o)
          t1 <- monotonic
          let outcome = either (const (Failed FailError ReasonInternal)) id fetched
          fp' <- maybe (pure Nothing) (const (identity j)) fp
          done <- clock
          let entry = do
                f <- fp
                f' <- fp'
                if f == f' then Just () else Nothing
                content <- storable outcome
                Just (Entry (jobSource j) f (fetchedAt done outcome) content)
          -- the entry is built here, in the worker, not later by the saver
          _ <- evaluate (length (show entry))
          pure (SourceRun (jobSource j) outcome Fresh (Just (realToFrac (t1 - t0))), entry)
    storable = \case
      Answered s -> Just (StoredAnswer s)
      Inapplicable na -> Just (StoredInapplicable na)
      Failed _ ReasonRateLimited -> Just StoredRateLimited
      _ -> Nothing
    fetchedAt done = \case
      Answered s -> snapFetchedAt s
      _ -> done

-- | Catch synchronous exceptions only.
trySync :: IO a -> IO (Either SomeException a)
trySync action = do
  r <- try action
  case r of
    Left e | Just (_ :: SomeAsyncException) <- fromException e -> throwIO e
    _ -> pure r

micros :: Double -> Int
micros s = max 0 (round (s * 1000000))
