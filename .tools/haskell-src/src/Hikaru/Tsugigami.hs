{-# LANGUAGE OverloadedStrings #-}
--
--
--
module Hikaru.Tsugigami (runTsugigami, sheets, sheetsOf, sheetLimit, sheetFooter) where

import qualified Data.ByteString as B
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import System.Exit (ExitCode(ExitFailure), exitWith)
import Text.Read (readMaybe)
import Hikaru.Compat.Json (pyStringFromText, pyStringToText)
import Hikaru.Compat.Stderr (writeStderrLine)
import Hikaru.Output (outputText)
import qualified Hikaru.Store.Paging as Paging

sheetLimit :: Int
sheetLimit = 28000

sheets :: Text -> Either Text [Text]
sheets = sheetsOf sheetLimit

sheetsOf :: Int -> Text -> Either Text [Text]
sheetsOf limit text =
  Paging.pages limit (pyStringFromText (T.dropWhileEnd (== '\n') text)) >>= traverse pyStringToText

runTsugigami :: [String] -> IO ()
runTsugigami args = case args of
  [path] -> hand path 1
  [path, number] -> maybe (refuse "何枚めかは、1 からの数で。") (hand path) (readMaybe number)
  _ -> outputText usage >> exitWith (ExitFailure 2)

hand :: FilePath -> Int -> IO ()
hand path n = do
  bytes <- B.readFile path
  text <- either (const (refuse "UTF-8 の文として読めませんでした。")) pure (TE.decodeUtf8' bytes)
  parts <- either refuse pure (sheets text)
  let total = length parts
      command k = T.concat [".tools/bin/tsugigami ", T.pack path, " ", T.pack (show k)]
      part = parts !! (n - 1)
      alreadyFooted = total == 1 && case reverse (T.lines part) of
        final : _ -> "（" `T.isPrefixOf` final && " 枚のうち " `T.isInfixOf` final && "）" `T.isSuffixOf` final
        [] -> False
  if n < 1 || n > total
    then refuse (T.concat ["（", T.pack (show total), " 枚までです）"])
    else outputText (if alreadyFooted then part <> "\n"
                     else T.concat [part, "\n\n", sheetFooter command total n, "\n"])

sheetFooter :: (Int -> Text) -> Int -> Int -> Text
sheetFooter command total n
  | n >= total = T.concat ["（", count, "。これで最後）"]
  | n == 1 && total == 2 = T.concat ["（", count, "。続きは：", command 2, "）"]
  | n == 1 = T.concat
      [ "（", count, "。残りは、順に待たずに、同じ回に並べて読む。一枚に一つずつ、"
      , command 2, " から ", command total, " までを、一度に出す。"
      , "命令は、このままの形で（前に cd などを足すと、長くなったぶん待たせる）。"
      , "一つの命令に何枚もつなぐと、長すぎて、また先頭だけになる。"
      , T.pack (show total), " 枚めに「これで最後」と出る）"
      ]
  | otherwise = T.concat ["（", count, "）"]
  where count = T.pack (show total ++ " 枚のうち " ++ show n ++ " 枚め")

refuse :: Text -> IO a
refuse message = writeStderrLine (pyStringFromText message) >> exitWith (ExitFailure 2)

usage :: Text
usage = T.unlines
  [ "つぎがみ（継紙）：長い文を、一度に読める大きさの紙に分けて、一枚ずつ渡す（読むだけ。何も書かない）。"
  , ""
  , "  .tools/bin/tsugigami ファイル      一枚めを出す"
  , "  .tools/bin/tsugigami ファイル 3    三枚めを出す"
  , ""
  , "行の境目で分ける。終わりの一行に、何枚めかが出る。一枚めには、全部で何枚かと、残りの読み方も出る"
  , "（残りは、一枚に一つずつのコマンドを、同じ回に並べて読む）。最後の一枚には「これで最後」と出る。"
  , "渡された紙を順に継げば、元の文に戻る。"
  ]
