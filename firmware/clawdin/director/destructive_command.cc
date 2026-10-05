#include "destructive_command.h"

#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace clawdin {
namespace {

char Lower(char c) { return (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c; }

bool IsSpace(char c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\v' || c == '\f'; }

bool IsQuote(char c) { return c == '"' || c == '\''; }

bool IsSeparator(char c) {
    return c == ';' || c == '&' || c == '|' || c == '\n' || c == '\r' || c == '(' || c == ')' ||
           c == '{' || c == '}' || c == '`';
}

bool StartsWith(const std::string& s, const char* prefix) {
    size_t n = std::strlen(prefix);
    return s.size() >= n && s.compare(0, n, prefix) == 0;
}

bool EndsWith(const std::string& s, const char* suffix) {
    size_t n = std::strlen(suffix);
    return s.size() >= n && s.compare(s.size() - n, n, suffix) == 0;
}

// "rm", "/bin/rm", "rm.exe", "Microsoft.PowerShell.Management\Remove-Item"...
// -> true only for the command word itself.
bool IsCommandWord(const std::string& token, const char* name) {
    if (token == name) {
        return true;
    }
    std::string slash_name = std::string("/") + name;
    std::string backslash_name = std::string("\\") + name;
    return EndsWith(token, slash_name.c_str()) || EndsWith(token, backslash_name.c_str()) ||
           token == std::string(name) + ".exe";
}

std::string StripQuotes(const std::string& token) {
    size_t b = 0;
    size_t e = token.size();
    while (b < e && IsQuote(token[b])) {
        b++;
    }
    while (e > b && IsQuote(token[e - 1])) {
        e--;
    }
    return token.substr(b, e - b);
}

// Line continuations join the next line to the command: "rm \<newline> -rf",
// PowerShell "Remove-Item `<newline> -Recurse", cmd "rd ^<newline> /s".
std::string JoinContinuations(const std::string& lower) {
    std::string out;
    out.reserve(lower.size());
    for (size_t i = 0; i < lower.size(); i++) {
        const char c = lower[i];
        if (c == '\\' || c == '`' || c == '^') {
            size_t j = i + 1;
            while (j < lower.size() && (lower[j] == ' ' || lower[j] == '\t')) j++;  // "\ <newline>"
            if (j < lower.size() && lower[j] == '\r') j++;
            if (j < lower.size() && lower[j] == '\n') {
                out.push_back(' ');
                i = j;
                continue;
            }
        }
        out.push_back(c);
    }
    return out;
}

using Tokens = std::vector<std::string>;

std::vector<Tokens> SplitSegments(const std::string& lower) {
    std::vector<Tokens> segments(1);
    std::string current;
    auto flush_token = [&]() {
        if (!current.empty()) {
            std::string t = StripQuotes(current);
            if (!t.empty()) {
                segments.back().push_back(t);
            }
            current.clear();
        }
    };
    for (char c : lower) {
        if (IsSeparator(c)) {
            flush_token();
            if (!segments.back().empty()) {
                segments.emplace_back();
            }
        } else if (IsSpace(c)) {
            flush_token();
        } else {
            current.push_back(c);
        }
    }
    flush_token();
    return segments;
}

bool IsShortFlagCluster(const std::string& t) {
    return t.size() >= 2 && t[0] == '-' && t[1] != '-';
}

// Windows switch cluster such as "/s", "/f/q" or "/q/s" (never a path like "/src").
bool IsSwitchCluster(const std::string& t) {
    if (t.size() < 2 || (t.size() % 2) != 0) {
        return false;
    }
    for (size_t i = 0; i < t.size(); i += 2) {
        if (t[i] != '/' || !(t[i + 1] >= 'a' && t[i + 1] <= 'z')) {
            return false;
        }
    }
    return true;
}

bool SwitchClusterHas(const std::string& t, char letter) {
    if (!IsSwitchCluster(t)) {
        return false;
    }
    for (size_t i = 1; i < t.size(); i += 2) {
        if (t[i] == letter) return true;
    }
    return false;
}

// "-Recurse", "-rec", "-r", "-Recurse:$true": PowerShell's -Recurse (any
// unambiguous abbreviation). Remove-Item's other parameters starting with r
// do not exist, so any "-r..." word counts.
bool IsPowerShellRecurse(const std::string& t) {
    if (t.size() < 2 || t[0] != '-' || t[1] != 'r') return false;
    std::string name = t.substr(0, t.find(':'));
    return std::string("-recurse").compare(0, name.size(), name) == 0 || name == "-r";
}

// PowerShell parameters of Remove-Item that a bash-style cluster check would
// misread ("-Force" has an r in it, but it is not recursive).
bool IsPowerShellParameter(const std::string& t) {
    static const char* const kParams[] = {"-force",   "-path",    "-literalpath", "-include",
                                          "-exclude", "-filter",  "-confirm",     "-whatif",
                                          "-verbose", "-credential", "-stream",   "-erroraction"};
    if (t.size() < 3 || t[0] != '-' || t[1] == '-') return false;
    std::string name = t.substr(0, t.find(':'));
    for (const char* p : kParams) {
        const std::string param(p);
        if (name.size() <= param.size() && param.compare(0, name.size(), name) == 0) return true;
    }
    return false;
}

// rm (GNU or PowerShell's alias of Remove-Item): any recursive delete. The
// user's rule is "rm -rf", but "rm -r" deletes a whole tree too and in
// PowerShell it IS Remove-Item -Recurse; a false positive only means
// approving on the PC.
bool RmIsDestructive(const Tokens& seg, size_t cmd_index) {
    for (size_t i = cmd_index + 1; i < seg.size(); i++) {
        const std::string& t = seg[i];
        if (t == "--") {
            break;
        }
        if (StartsWith(t, "--")) {
            if (StartsWith(t, "--recursive")) return true;
            continue;
        }
        if (IsPowerShellRecurse(t)) return true;
        if (IsPowerShellParameter(t)) continue;
        if (IsShortFlagCluster(t) && t.find('r') != std::string::npos) return true;  // -rf, -fr, -R
    }
    return false;
}

// The other Remove-Item aliases: del, erase, rd, rmdir, ri, Remove-Item.
bool HasRecurseOption(const Tokens& seg, size_t cmd_index) {
    for (size_t k = cmd_index + 1; k < seg.size(); k++) {
        if (IsPowerShellRecurse(seg[k])) return true;
    }
    return false;
}

bool GitIsDestructive(const Tokens& seg, size_t git_index) {
    // Find the git subcommand: first token after "git" that is not an option
    // (and not the value of -C / -c).
    size_t i = git_index + 1;
    while (i < seg.size()) {
        const std::string& t = seg[i];
        if (t == "-c" || t == "--git-dir" || t == "--work-tree") {  // lowercased: covers -C too
            i += 2;
            continue;
        }
        if (!t.empty() && t[0] == '-') {
            i++;
            continue;
        }
        break;
    }
    if (i >= seg.size()) {
        return false;
    }
    const std::string& sub = seg[i];
    if (sub == "push") {
        for (size_t k = i + 1; k < seg.size(); k++) {
            const std::string& t = seg[k];
            // --force, --force-with-lease, --force-if-includes, --mirror,
            // --delete; -f and clusters like -fu; -d (delete).
            if (StartsWith(t, "--force") || t == "--mirror" || t == "--delete") return true;
            if (IsShortFlagCluster(t) &&
                (t.find('f') != std::string::npos || t.find('d') != std::string::npos)) {
                return true;
            }
            // "+main" forces that ref; ":main" deletes it on the remote.
            if (!t.empty() && (t[0] == '+' || (t[0] == ':' && t.size() > 1))) return true;
        }
    } else if (sub == "reset") {
        for (size_t k = i + 1; k < seg.size(); k++) {
            if (seg[k] == "--hard") return true;
        }
    }
    return false;
}

bool IsDriveSpec(const std::string& a) {
    return a.size() >= 2 && a[1] == ':' && a[0] >= 'a' && a[0] <= 'z' &&
           (a.size() == 2 || a[2] == '\\' || a[2] == '/');
}

bool SegmentIsDestructive(const Tokens& seg) {
    for (size_t i = 0; i < seg.size(); i++) {
        const std::string& t = seg[i];
        if (IsCommandWord(t, "rm") && RmIsDestructive(seg, i)) {
            return true;
        }
        if (IsCommandWord(t, "git") && GitIsDestructive(seg, i)) {
            return true;
        }
        if (IsCommandWord(t, "remove-item") || IsCommandWord(t, "ri")) {
            if (HasRecurseOption(seg, i)) return true;  // -Recurse / -r / -rec
        }
        if (IsCommandWord(t, "rd") || IsCommandWord(t, "rmdir")) {
            for (size_t k = i + 1; k < seg.size(); k++) {
                if (SwitchClusterHas(seg[k], 's')) return true;  // cmd: rd /s
            }
            if (HasRecurseOption(seg, i)) return true;  // PowerShell alias: rd -r
        }
        if (IsCommandWord(t, "del") || IsCommandWord(t, "erase")) {
            for (size_t k = i + 1; k < seg.size(); k++) {
                if (SwitchClusterHas(seg[k], 'f') || SwitchClusterHas(seg[k], 's')) return true;
            }
            if (HasRecurseOption(seg, i)) return true;  // PowerShell alias: del -Recurse
        }
        if (IsCommandWord(t, "format") || t == "format.com") {
            // Windows "format c: /q", "format /fs:ntfs d:": a drive letter or
            // a format switch anywhere after it.
            for (size_t k = i + 1; k < seg.size(); k++) {
                const std::string& a = seg[k];
                if (IsDriveSpec(a) || StartsWith(a, "/fs:") || StartsWith(a, "/v:") ||
                    StartsWith(a, "/a:") || a == "/q" || a == "/x" || a == "/y" || a == "/u" ||
                    (IsSwitchCluster(a) && (SwitchClusterHas(a, 'q') || SwitchClusterHas(a, 'x')))) {
                    return true;
                }
            }
        }
        if (StartsWith(t, "format-volume") || IsCommandWord(t, "format-volume") ||
            IsCommandWord(t, "clear-disk")) {
            return true;
        }
        if (StartsWith(t, "mkfs") || t.find("/mkfs") != std::string::npos) {
            return true;
        }
        if (IsCommandWord(t, "dd")) {
            for (size_t k = i + 1; k < seg.size(); k++) {
                if (StartsWith(seg[k], "if=") || StartsWith(seg[k], "of=/dev/")) return true;
            }
        }
    }
    return false;
}

// What PowerShell reads as ASCII but is not: the dashes it takes for '-'
// (U+2013, U+2014, U+2015: "rm C:\p <U+2013>r" is Remove-Item -Recurse), its
// typographic quotes (U+2018..U+201B, U+201C..U+201E) and the whitespace it
// splits on (NBSP, NEL, U+1680, U+2000..U+200A, U+2028, U+2029, U+202F,
// U+205F, U+3000). Byte by byte on the UTF-8; anything else is kept as it is.
// tools/relay/destructive_command.py (_POWERSHELL_FOLD) has the same table.
std::string FoldPowerShellPunctuation(const char* text) {
    std::string out;
    const unsigned char* p = reinterpret_cast<const unsigned char*>(text);
    while (*p != 0) {
        uint32_t cp = 0;
        size_t len = 0;
        if (p[0] == 0xC2 && (p[1] == 0xA0 || p[1] == 0x85)) {
            cp = p[1];
            len = 2;
        } else if ((p[0] == 0xE1 || p[0] == 0xE2 || p[0] == 0xE3) && (p[1] & 0xC0) == 0x80 &&
                   (p[2] & 0xC0) == 0x80) {
            cp = ((p[0] & 0x0Fu) << 12) | ((p[1] & 0x3Fu) << 6) | (p[2] & 0x3Fu);
            len = 3;
        }
        char ascii = 0;
        if (cp == 0x2013 || cp == 0x2014 || cp == 0x2015) {
            ascii = '-';
        } else if (cp >= 0x2018 && cp <= 0x201B) {
            ascii = '\'';
        } else if (cp >= 0x201C && cp <= 0x201E) {
            ascii = '"';
        } else if (cp == 0xA0 || cp == 0x85 || cp == 0x1680 || (cp >= 0x2000 && cp <= 0x200A) ||
                   cp == 0x2028 || cp == 0x2029 || cp == 0x202F || cp == 0x205F || cp == 0x3000) {
            ascii = ' ';
        }
        if (ascii != 0) {
            out.push_back(ascii);
            p += len;
        } else {
            out.push_back(static_cast<char>(*p));
            p++;
        }
    }
    return out;
}

}  // namespace

bool IsDestructiveCommand(const char* text) {
    if (text == nullptr || text[0] == '\0') {
        return false;
    }
    std::string lower;
    for (char c : FoldPowerShellPunctuation(text)) {
        lower.push_back(Lower(c));
    }
    lower = JoinContinuations(lower);

    // Lowercase without whitespace or quotes: catches what hides behind
    // quoting or variables (X="rm -rf /"; $X).
    std::string compact;
    for (char c : lower) {
        if (!IsSpace(c) && !IsQuote(c)) {
            compact.push_back(c);
        }
    }

    // Patterns that are easier to see without whitespace (fail closed).
    static const char* const kCompactPatterns[] = {
        ":(){",       ">/dev/sd",   ">/dev/nvme",  ">/dev/hd",  ">/dev/disk", ">/dev/mmcblk",
        "of=/dev/sd", "of=/dev/nvme", "of=/dev/hd", "of=/dev/disk", "of=/dev/mmcblk",
        "rm-rf",      "rm-fr",      "rm-r-f",      "rm-f-r",    "rm--recursive",
        "push--force", "push--mirror", "reset--hard", "format-volume", "clear-disk",
    };
    for (const char* pattern : kCompactPatterns) {
        if (compact.find(pattern) != std::string::npos) {
            return true;
        }
    }
    if (compact.find("remove-item") != std::string::npos && compact.find("-recurse") != std::string::npos) {
        return true;
    }
    if (lower.find("dd if=") != std::string::npos) {
        return true;
    }

    for (const Tokens& seg : SplitSegments(lower)) {
        if (SegmentIsDestructive(seg)) {
            return true;
        }
    }
    return false;
}

}  // namespace clawdin
