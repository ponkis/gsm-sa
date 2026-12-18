#pragma once
#include <string>
#include <string_view>
#include <vector>

namespace gsm {

// Converts UTF-8 user text into the game's 8-bit GXT charset and removes anything the
// font engine would interpret as formatting (~tokens~, leading '*', control chars).
// Characters the font lacks are transliterated (ã -> a, “ -> ") or dropped (emoji).
std::string Utf8ToGxt(std::string_view utf8);

// Splits already-converted GXT text into subtitle-sized chunks (sentence, then comma,
// then word boundaries).
std::vector<std::string> SplitSubtitles(const std::string& gxt, size_t maxLen = 90);

} // namespace gsm
