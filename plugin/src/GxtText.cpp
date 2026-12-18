#include "GxtText.h"

#include <cstdint>

namespace gsm {
namespace {

// Decodes one UTF-8 code point; returns U+FFFD on malformed input.
char32_t NextCodePoint(std::string_view s, size_t& i) {
    auto byte = [&](size_t k) { return static_cast<uint8_t>(s[k]); };
    uint8_t c = byte(i++);
    if (c < 0x80) return c;
    int extra = (c >= 0xF0) ? 3 : (c >= 0xE0) ? 2 : (c >= 0xC0) ? 1 : -1;
    if (extra < 0 || i + extra > s.size()) return 0xFFFD;
    char32_t cp = c & (0x3F >> extra);
    for (int k = 0; k < extra; ++k) {
        uint8_t cc = byte(i++);
        if ((cc & 0xC0) != 0x80) return 0xFFFD;
        cp = (cp << 6) | (cc & 0x3F);
    }
    return cp;
}

// GXT code for characters the SA font has (see gta-reversed GxtChar.cpp). 0 = not present.
unsigned char GxtCode(char32_t cp) {
    static const char32_t upper[] = {U'À', U'Á', U'Â', U'Ä', U'Æ', U'Ç', U'È', U'É', U'Ê', U'Ë', U'Ì', U'Í', U'Î', U'Ï',
                                     U'Ò', U'Ó', U'Ô', U'Ö', U'Ù', U'Ú', U'Û', U'Ü', U'ß'};
    static const char32_t lower[] = {U'à', U'á', U'â', U'ä', U'æ', U'ç', U'è', U'é', U'ê', U'ë', U'ì', U'í', U'î', U'ï',
                                     U'ò', U'ó', U'ô', U'ö', U'ù', U'ú', U'û', U'ü'};
    for (size_t k = 0; k < std::size(upper); ++k)
        if (upper[k] == cp) return static_cast<unsigned char>(0x80 + k);  // 0x80..0x96
    for (size_t k = 0; k < std::size(lower); ++k)
        if (lower[k] == cp) return static_cast<unsigned char>(0x97 + k);  // 0x97..0xAC
    switch (cp) {
    case U'Ñ': return 0xAD;
    case U'ñ': return 0xAE;
    case U'¿': return 0xAF;
    case U'¡': return '^';  // the font draws ASCII '^' as an inverted exclamation mark
    default: return 0;
    }
}

const char* Transliterate(char32_t cp) {
    switch (cp) {
    case U'Ã': case U'Å': return "A";
    case U'ã': case U'å': return "a";
    case U'Õ': case U'Ø': return "O";
    case U'õ': case U'ø': return "o";
    case U'Œ': return "OE";
    case U'œ': return "oe";
    case U'Ý': case U'Ÿ': return "Y";
    case U'ý': case U'ÿ': return "y";
    case U'“': case U'”': case U'„': case U'«': case U'»': return "\"";
    case U'‘': case U'’': case U'‚': case U'´': case U'`': return "'";
    case U'–': case U'—': return "-";
    case U'…': return "...";
    case U'€': return "EUR";
    case 0x00A0: return " ";
    default: return nullptr;
    }
}

} // namespace

std::string Utf8ToGxt(std::string_view utf8) {
    std::string out;
    out.reserve(utf8.size());
    size_t i = 0;
    while (i < utf8.size()) {
        char32_t cp = NextCodePoint(utf8, i);
        if (cp < 0x80) {
            char c = static_cast<char>(cp);
            if (c < 0x20 || c == 0x7F) c = ' ';          // control chars underflow the glyph table
            switch (c) {
            case '~': continue;                          // starts a formatting token
            case '^': continue;                          // would render as '¡'
            case '[': c = '('; break;                    // renders as '<'
            case ']': c = ')'; break;                    // renders as '>'
            case '_': c = ' '; break;
            default: break;
            }
            out.push_back(c);
            continue;
        }
        if (unsigned char g = GxtCode(cp)) {
            out.push_back(static_cast<char>(g));
        } else if (const char* t = Transliterate(cp)) {
            out += t;
        }
        // anything else (emoji, CJK, ...) is dropped
    }

    // collapse whitespace, trim, and never start with '*' (suppresses drawing)
    std::string clean;
    clean.reserve(out.size());
    for (char c : out) {
        if (c == ' ' && (clean.empty() || clean.back() == ' ')) continue;
        clean.push_back(c);
    }
    while (!clean.empty() && clean.back() == ' ') clean.pop_back();
    size_t start = clean.find_first_not_of("* ");
    return start == std::string::npos ? std::string() : clean.substr(start);
}

std::vector<std::string> SplitSubtitles(const std::string& gxt, size_t maxLen) {
    std::vector<std::string> chunks;
    std::string rest = gxt;
    auto isEnd = [](char c) { return c == '.' || c == '!' || c == '?'; };

    while (!rest.empty()) {
        if (rest.size() <= maxLen) {
            chunks.push_back(rest);
            break;
        }
        size_t cut = std::string::npos;
        // prefer the last sentence end within the limit, then a comma, then a space
        for (size_t k = maxLen; k > maxLen / 3 && cut == std::string::npos; --k)
            if (isEnd(rest[k - 1]) && (k == rest.size() || rest[k] == ' ')) cut = k;
        for (size_t k = maxLen; k > maxLen / 3 && cut == std::string::npos; --k)
            if (rest[k - 1] == ',' && rest[k] == ' ') cut = k;
        for (size_t k = maxLen; k > 0 && cut == std::string::npos; --k)
            if (rest[k] == ' ') cut = k;
        if (cut == std::string::npos) cut = maxLen;  // one giant word

        std::string piece = rest.substr(0, cut);
        while (!piece.empty() && piece.back() == ' ') piece.pop_back();
        if (!piece.empty()) chunks.push_back(piece);
        size_t next = rest.find_first_not_of(' ', cut);
        rest = (next == std::string::npos) ? std::string() : rest.substr(next);
    }
    return chunks;
}

} // namespace gsm
