// Detects "obviously destructive" shell commands in a permission prompt hint.
//
// Clawdin may approve Claude Code permission prompts from the device, except
// when the visible command matches one of these patterns (case-insensitive):
//   rm -rf and any recursive rm (-r/-R/--recursive; in PowerShell "rm -r" is
//     Remove-Item -Recurse),
//   git push --force / -f (also --force-with-lease, clusters like -fu,
//     "+ref" and ":ref" refspecs, --mirror, --delete / -d),
//   git reset --hard,
//   Remove-Item -Recurse and its aliases (ri, del, erase, rd, rmdir) with any
//     abbreviation of -Recurse, also module-qualified
//     (Microsoft.PowerShell.Management\Remove-Item),
//   rd /s, rmdir /s, del /f (and /s), erase /f,
//   format <drive>: or format /fs:..., Format-Volume, Clear-Disk, mkfs*,
//   dd if= and dd of=/dev/..., fork bomb ":(){", redirection to raw disks
//   "> /dev/sd*" (also nvme/hd/disk/mmcblk).
// Line continuations ("", PowerShell "`", cmd "^" before a newline) are
// joined first, and a quote- and space-free copy of the text is also searched
// (catches X="rm -rf /"; $X).
//
// The matcher is deliberately conservative: a false positive only means the
// user has to approve on the PC. Pure C++, no ESP-IDF dependencies.
#pragma once

namespace clawdin {

// Returns true when `text` (UTF-8 or ASCII, may be null) contains a command
// that must not be approved from the device.
bool IsDestructiveCommand(const char* text);

}  // namespace clawdin
