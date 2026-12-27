module Test.OpenRouterJson (tests) where

import Control.Monad (forM_)
import Data.ByteString (ByteString)
import qualified Data.ByteString.Char8 as BC
import Data.Ratio ((%))
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (Assertion, assertEqual, testCase, (@?=))

import Nokori.Provider.OpenRouterJson (parseBalance)

-- Use raw bytes throughout. A JSON encoder would erase duplicate keys and
-- could normalize the very exponents these tests exercise.
totals :: ByteString -> ByteString -> ByteString
totals credits usage =
  "{\"data\":{\"total_credits\":" <> credits <> ",\"total_usage\":" <> usage <> "}}"

reject :: ByteString -> Assertion
reject body = assertEqual (show (BC.take 200 body)) Nothing (parseBalance body)

tests :: TestTree
tests = testGroup "OpenRouter account balance"
  [ testCase "subtract account usage only, ignoring grants, key caps and unrelated metadata" $ do
      parseBalance
        "{\"data\":{\"total_credits\":12.34,\"total_usage\":5.679,\"grant_credits\":50,\"grant_usage\":3,\"limit_remaining\":41,\"usage\":1},\"meta\":[null,{\"total_usage\":5}]}"
        @?= Just (6661 % 1000)
      reject "{\"data\":{\"grant_credits\":10,\"grant_usage\":3,\"limit_remaining\":4}}"
      reject "{\"data\":{\"limit\":50,\"usage\":13,\"limit_remaining\":37}}"
  , testCase "actual zero, exact cancellation and a sub-cent overdraft" $ do
      parseBalance (totals "0" "0") @?= Just 0
      parseBalance (totals "1.2300" "1.23") @?= Just 0
      parseBalance (totals "12345678901234567.000001" "12345678901234567") @?= Just (1 % 1000000)
      parseBalance (totals "5" "5.000000000000000000001") @?= Just (-1 % 10 ^ (21 :: Int))
  , testCase "extreme permitted coefficients and scales survive exact subtraction in either order" $ do
      let large = "1" <> BC.replicate 39 '0' <> "e30"
          small = "1E-30"
          delta = (10 ^ (99 :: Int) - 1) % 10 ^ (30 :: Int)
      parseBalance (totals large small) @?= Just delta
      parseBalance (totals small large) @?= Just (negate delta)
      parseBalance (totals "1.2e+31" "1.2e-29") @?= Just (12 * 10 ^ (30 :: Int) - 12 / 10 ^ (30 :: Int))
      parseBalance (totals ("1e" <> BC.replicate 126 '0') "0") @?= Just 1
  , testCase "field order, escaped keys, quoted numbers in metadata and JSON whitespace" $ do
      parseBalance
        "\n{\"meta\":\"\\\"1e99999\\\\\",\"currency\":\"USD\",\"d\\u0061ta\": {\"total_\\u0075sage\": 2, \"unit\":\"USD\",\"total_credits\": 3}}\t\r "
        @?= Just 1
  , testCase "refuse exponents that would wrap to plausible values in a machine integer" $
      forM_ ["1e18446744073709551616", "1E-18446744073709551616", "0e18446744073709551616", "1.0e18446744073709551617"] $ \bad -> do
        reject (totals bad "1")
        reject (totals "1" bad)
  , testCase "either total must be a nonnegative JSON number within the input limits" $
      forM_ [ "", "true", "false", "null", "[]", "{}", "\"1\"", "\"\"", "-1", "-0.01"
            , "NaN", "Infinity", "-Infinity", "+1", "01", ".5", "1.", "1e", "1e+", "1 e2"
            , "1e31", "1e-31", "1.0e-30", "1.2e32", "1e-9223372036854775808"
            , "1e" <> BC.replicate 127 '0'
            , BC.replicate 41 '9', "1" <> BC.replicate 40 '0', BC.replicate 100000 '1'
            , "1e" <> BC.replicate 100000 '9'
            ] $ \bad -> do
        reject (totals bad "1")
        reject (totals "1" bad)
  , testCase "reject duplicate data or totals even with escaped spellings, in either order" $ do
      let first = "\"data\":{\"total_credits\":9,\"total_usage\":2}"
          second = "\"d\\u0061ta\":{\"total_credits\":5,\"total_usage\":1}"
      forM_ [(first, second), (second, first)] $ \(a, b) ->
        reject ("{" <> a <> "," <> b <> "}")
      forM_ ["\"total_credits\":3", "\"total_usage\":4", "\"total\\u005fcredits\":3", "\"total_usag\\u0065\":null"] $ \extra -> do
        reject ("{\"data\":{" <> extra <> ",\"total_credits\":7,\"total_usage\":1}}")
        reject ("{\"data\":{\"total_credits\":7,\"total_usage\":1," <> extra <> "}}")
  , testCase "reject contradictory currency, units and error responses" $
      forM_ [ "\"currency\":\"EUR\"", "\"currency\":null", "\"currency\":\"USD\",\"currency\":\"GBP\""
            , "\"unit\":\"cents\"", "\"units\":12", "\"error\":{\"code\":401}"
            ] $ \extra -> do
        reject ("{" <> extra <> ",\"data\":{\"total_credits\":9,\"total_usage\":1}}")
        reject ("{\"data\":{\"total_credits\":9,\"total_usage\":1," <> extra <> "}}")
  , testCase "require one complete UTF-8 object with both fields under data" $
      forM_ [ "", "{}", "null", "[]", "{\"data\":[]}", "{\"data\":null}"
            , "{\"data\":{\"total_credits\":1}}", "{\"data\":{\"total_usage\":0}}"
            , "{\"total_credits\":7,\"total_usage\":3}", totals "7" "3" <> "{}"
            , BC.init (totals "7" "3"), totals "7" "3" <> "\v"
            , "{\"data\":{\"total_credits\":7,\"total_usage\":3},\"x\":\"\xff\"}"
            , "{\"data\":{\"total_credits\":7,\"total_usage\":3},\"x\":\"\\ud800\"}"
            , "{\"data\":{\"total_credits\":7,\"total_usage\":3},\"x\":[1,]}"
            ] reject
  ]
