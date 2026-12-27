-- | Closed failure codes shared by the direct HTTP providers.
module Nokori.Provider.Http (httpOutcome) where

import Nokori.Model
import Nokori.Seam.Http (HttpFailure (..))

httpOutcome :: HttpFailure -> SourceOutcome
httpOutcome = \case
  HttpTimeout -> Failed FailUnavailable ReasonTimeout
  HttpNetwork -> Failed FailUnavailable ReasonNetworkError
  HttpTooLarge -> Failed FailError ReasonResponseTooLarge
  HttpTrustUnavailable -> Failed FailUnavailable ReasonTlsTrustUnavailable
  HttpRefused -> Failed FailError ReasonInternal
