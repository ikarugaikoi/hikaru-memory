-- | Keep dialogue reflections separate from independent activity notes.
-- Only dialogue evidence is eligible for review as a standing instruction.
-- Reading notes stay in the activity log and can lose weight over time.
module Hikaru.OwnTime.Reflection
  ( CAEvidence(..), AboutUs, AboutMe, Reflection(..)
  , aboutUs, aboutMe, Proposal, proposeForOka
  ) where

import Data.List.NonEmpty (NonEmpty)
import Data.Text (Text)
import Hikaru.OwnTime.Michikusa (Footprint)

-- | CA の判への指し示し（ひとときの ID と時刻、判の一文）。
data CAEvidence = CAEvidence
  { caMoment :: Text
  , caJudgement :: Text
  }
  deriving (Eq, Show)

-- | わたしたちのあいだの反思。拠りどころは CA の判だけ。
newtype AboutUs = AboutUs (NonEmpty CAEvidence)
  deriving (Eq, Show)

-- | わたし自身の読書・歩みの反思。拠りどころはみちくさだけ。
newtype AboutMe = AboutMe (NonEmpty Footprint)
  deriving (Eq, Show)

data Reflection = Us AboutUs | Me AboutMe
  deriving (Eq, Show)

aboutUs :: NonEmpty CAEvidence -> AboutUs
aboutUs = AboutUs

aboutMe :: NonEmpty Footprint -> AboutMe
aboutMe = AboutMe

-- | 丘の上について、ユーザーと相談する案。'proposeForOka' でしか作れない。
newtype Proposal = Proposal AboutUs
  deriving (Eq, Show)


-- | 丘の上へ出せるのは、わたしたちのあいだの反思だけ。'AboutMe' を渡すと、型が合わない。
proposeForOka :: AboutUs -> Proposal
proposeForOka = Proposal
