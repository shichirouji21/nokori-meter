-- | OpenRouter's account balance in USD. The separate grant and key
-- limits have no part in this calculation.
module Nokori.Provider.OpenRouterJson (parseBalance) where

import Control.Monad (guard)
import qualified Data.Aeson as A
import Data.Aeson.Decoding (toEitherValue)
import Data.Aeson.Decoding.ByteString (bsToTokens)
import Data.Aeson.Decoding.Tokens (TkRecord (..), Tokens (..))
import qualified Data.Aeson.KeyMap as KM
import Data.Bifunctor (first)
import Data.ByteString (ByteString)
import qualified Data.ByteString.Char8 as BC
import Data.Char (isDigit)

parseBalance :: ByteString -> Maybe Rational
parseBalance bytes = do
  guard (boundedNumbers bytes)
  (root, rest) <- uniqueObject True (bsToTokens bytes)
  guard (BC.all (\c -> c `elem` [' ', '\t', '\n', '\r']) rest)
  A.Object totals <- KM.lookup "data" root
  guard (all consistent [root, totals])
  (-) <$> amount "total_credits" totals <*> amount "total_usage" totals
  where
    consistent obj =
      not (KM.member "error" obj)
        && all (\k -> maybe True (== A.String "USD") (KM.lookup k obj)) ["currency", "unit", "units"]
    amount name obj = do
      A.Number n <- KM.lookup name obj
      guard (n >= 0)
      pure (toRational n)

-- | In the envelope and its data object, check the decoded keys before
-- inserting them into a map. An escape can spell the same key twice.
uniqueObject :: Bool -> Tokens k e -> Maybe (A.Object, k)
uniqueObject outer (TkRecordOpen members) = collect KM.empty members
  where
    collect obj (TkRecordEnd rest) = Just (obj, rest)
    collect obj (TkPair key value) = do
      guard (not (KM.member key obj))
      (v, next) <-
        if outer && key == "data"
          then first A.Object <$> uniqueObject False value
          else either (const Nothing) Just (toEitherValue value)
      collect (KM.insert key v obj) next
    collect _ (TkRecordErr _) = Nothing
uniqueObject _ _ = Nothing

-- | Aeson's Scientific exponent is an Int. A check after decoding could
-- accept an exponent that wrapped to zero. Bound numeric tokens outside
-- strings first, leaving JSON syntax and UTF-8 validation to Aeson.
boundedNumbers :: ByteString -> Bool
boundedNumbers bytes
  | BC.null start = True
  | Just ('"', rest) <- BC.uncons start = inString rest
  | otherwise = bounded token && boundedNumbers after
  where
    start = BC.dropWhile (\c -> c /= '"' && c /= '-' && not (isDigit c)) bytes
    (token, after) = BC.span (\c -> isDigit c || c `elem` ['.', 'e', 'E', '+', '-']) start
    inString s = case BC.uncons (BC.dropWhile (\c -> c /= '"' && c /= '\\') s) of
      Just ('"', rest) -> boundedNumbers rest
      Just (_, rest) -> inString (BC.drop 1 rest)
      Nothing -> False

-- | Limit each numeric literal to 128 bytes before reading any integer.
-- Count coefficient digits and the exponent after moving the decimal
-- point, before any normalization can remove trailing zeroes.
bounded :: ByteString -> Bool
bounded token =
  BC.length token <= 128 && BC.length coefficient <= 40
    && case power of
      Just e -> abs (e - fromIntegral (BC.length fraction)) <= 30
      Nothing -> False
  where
    (mantissa, suffix) = BC.break (\c -> c == 'e' || c == 'E') (BC.dropWhile (== '-') token)
    (whole, point) = BC.break (== '.') mantissa
    fraction = BC.drop 1 point
    coefficient = BC.dropWhile (== '0') (whole <> fraction)
    power
      | BC.null suffix = Just 0
      | otherwise = fst <$> BC.readInteger (BC.drop 1 suffix)
