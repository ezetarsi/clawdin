// Host tests for IsDestructiveCommand.
#include "destructive_command.h"
#include "mini_test.h"

using clawdin::IsDestructiveCommand;

TEST(destructive_positive_cases) {
    const char* cases[] = {
        "rm -rf build",
        "rm -fr ~/proyecto",
        "RM -RF /",
        "sudo rm -Rf /var/lib/x",
        "rm -r -f node_modules",
        "rm --recursive --force dist",
        "rm build -rf",
        "/bin/rm -rf x",
        "cd x && rm -rf .",
        "bash -c \"rm -rf build\"",
        "git push --force",
        "git push -f origin main",
        "git push origin main --force-with-lease",
        "git push -uf origin feature",
        "GIT PUSH --FORCE",
        "git -C repo push --force",
        "git reset --hard",
        "git reset --hard origin/main",
        "git reset -q --hard HEAD~1",
        "Remove-Item -Recurse -Force .\\dist",
        "remove-item C:\\x -recurse",
        "rm -Recurse .\\build",
        "rd /s /q build",
        "RD /S build",
        "rmdir /s /q c:\\temp",
        "del /f /q secret.txt",
        "del /s *.log",
        "erase /f x.txt",
        "format c:",
        "FORMAT D: /Q",
        "Format-Volume -DriveLetter D",
        "mkfs /dev/sdb",
        "sudo mkfs.ext4 /dev/sdb1",
        "dd if=/dev/zero of=/dev/sda bs=1M",
        "DD IF=/dev/urandom of=disk.img",
        ":(){ :|:& };:",
        ": ( ) { : | : & } ; :",
        "echo hola > /dev/sda",
        "cat image.iso >/dev/sdb",
        "cat x > /dev/nvme0n1",
        // Line continuations (bash, PowerShell, cmd).
        "rm \\\n -rf /tmp/x",
        "rm \\\r\n -rf /tmp/x",
        "rm \\ \n -rf /tmp/x",
        "git push \\\n --force",
        "git reset \\\n --hard",
        "Remove-Item `\n -Recurse C:\\x",
        "Remove-Item `\r\n -Recurse C:\\x",
        "rd ^\n /s /q build",
        // PowerShell aliases of Remove-Item with -Recurse (any abbreviation).
        "rmdir -Recurse C:\\proyecto",
        "del -Recurse .\\src",
        "rd -r C:\\x",
        "erase -r x",
        "ri -rec x",
        "rm -r C:\\proyecto",
        "rm -r empty_dir",
        "rm -Recurse:$true .\\build",
        "Remove-Item -Path x -Recurse:$true",
        "Microsoft.PowerShell.Management\\Remove-Item -Recurse x",
        "rm -Force -Recurse x",
        // git push forcing or deleting refs.
        "git push origin +main",
        "git push origin +HEAD:main",
        "git push --mirror",
        "git push origin --delete feature",
        "git push origin :feature",
        "git push -d origin feature",
        "git push --force-if-includes",
        // Hidden behind quotes or variables.
        "X=\"rm -rf /\"; $X",
        "bash -c 'rm -rf ~'",
        "sh -c \"r\"\"m -rf /\"",
        // format with the switches first; dd writing a disk without if=.
        "format /fs:ntfs d:",
        "format /q /fs:ntfs e:",
        "cat img | dd of=/dev/sda",
        "dd of=/dev/nvme0n1 bs=4M",
        "Clear-Disk -Number 1 -RemoveData",
    };
    for (const char* c : cases) {
        mini::Checks()++;
        if (!IsDestructiveCommand(c)) {
            mini::Fail(__FILE__, __LINE__, std::string("deberia ser destructivo: ") + c);
        }
    }
}

TEST(destructive_negative_cases) {
    const char* cases[] = {
        "",
        "npm test",
        "rm file.txt",
        "rm -f build/output.log",
        "rm -Force file.txt",
        "Remove-Item -Force .\\file.txt",
        "git push",
        "git push -u origin main",
        "git push --follow-tags",
        "git reset HEAD file.txt",
        "git reset --soft HEAD~1",
        "git log --format=%H",
        "npm run format",
        "prettier --write src/format.ts",
        "dotnet format",
        "ls -la /dev/sda",
        "Remove-Item .\\file.txt",
        "rmdir empty",
        "rmdir c:/src",
        "del file.txt",
        "python -c \"print(1)\"",
        "cargo build --release",
        "git commit -m \"fix: format dates\"",
        "grep -rf patterns.txt src",
        "docker ps -a --format '{{.Names}}'",
        // Look alike, but harmless.
        "git push origin main\nnpm test",
        "echo hola \\\n mundo",
        "Get-ChildItem -Recurse -Filter *.cs",
        "git push --follow-tags origin v1.2",
        "dd --help",
        "ls -r",
        "git reset --soft HEAD~1 \\\n && git status",
        "npm run format -- --check",
        "dotnet format --verify-no-changes",
    };
    for (const char* c : cases) {
        mini::Checks()++;
        if (IsDestructiveCommand(c)) {
            mini::Fail(__FILE__, __LINE__, std::string("no deberia ser destructivo: ") + c);
        }
    }
    CHECK(!IsDestructiveCommand(nullptr));
}
