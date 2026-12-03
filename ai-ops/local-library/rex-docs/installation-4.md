# Server Installing on Windows

Rex can run as a server on Windows so that clients can access it as a
remote host.

On Windows, every server is a personal server, which runs as your own
account. You can configure the Rex server to start at boot or at sign-in,
as [Running on Windows](/rex/docs/windows/running) explains. [Server Modes](/rex/docs/linux/server-modes), [Shared Server](/rex/docs/linux/shared-server) and [Login Server](/rex/docs/linux/login-server) *do not apply to Windows*.

## System Requirements

| Requirement | Supported |
| --- | --- |
| Release | Windows 10 1809 or later |
| Architecture | x86-64 with SSE4.2, ARM64 |
| Packages | WinGet, MSI, or Zip |

## Install

Rex isn’t signed yet, so Windows may warn that the publisher is unknown.

Every installation scenario installs `rex.exe` and puts it on your PATH,
but **does not automatically start a server or install a Windows Service.** You must do this manually with `rex server install` after Rex is installed.

Pick a way to install Rex. WinGet (MSI) is the recommended way.

WinGet (MSI)WinGetMSIZip

WinGet installs Rex from the [MSI](#msi), for every account on the
machine. This also works on ARM64.

```
winget source add --name rex --arg https://pkgs.superlogical.com/rex/winget --type Microsoft.Rest --explicit
winget install Superlogical.RexServer --source rex --installer-type msi
```

Adding the Rex WinGet source needs administrator rights, so run the first
line in a terminal opened with **Run as administrator**.

After installation, `rex` is on your `PATH`. PATH changes only reach new
terminals, so open a new terminal to check.

## Channels

Rex publishes to three channels, each with its own WinGet package:

| Channel | Package | What it gets |
| --- | --- | --- |
| `stable` | `Superlogical.RexServer` | Tagged stable releases |
| `preview` | `Superlogical.RexServer.Preview` | Tagged previews of the next release |
| `snapshot` | `Superlogical.RexServer.Snapshot` | Development builds |

The install commands use `stable`.

To switch channels, remove the package you have, as [Removing Rex](#removing-rex) shows, then install the other one with `--source rex`.

## Package Contents

All packages have the same set of files:

| File | What it is |
| --- | --- |
| `rex.exe` | The server and the CLI, in one binary |
| `OpenConsole.exe` | The console host from Windows Terminal |
| `LICENSE-OpenConsole.txt` | The license of `OpenConsole.exe` |

Each way of installing puts them in its own folder:

* **WinGet (MSI)** and **MSI** put them in `%ProgramFiles%\Rex Server`, and
  add it to the system PATH.
* **WinGet** puts them in a folder under `%LocalAppData%\Microsoft\WinGet\Packages` whose name starts with `Superlogical.RexServer_`, and adds it to your user PATH.
* **Zip** leaves them in the folder you extract it into. Add that folder to
  your user PATH yourself.

## Removing Rex

**Run `rex server uninstall` before you remove the package.** Otherwise the
Windows Service or sign-in entry that `rex server install` made is left
pointing at a `rex.exe` that’s gone. Removing the service needs a terminal
opened with **Run as administrator**.

Removing the package doesn’t stop a server that’s running, so stop it with `rex server stop`. Then remove the package. For the zip, use a normal
terminal, because WinGet won’t remove it from one opened with **Run as
administrator**:

```
winget uninstall --id Superlogical.RexServer --source rex
```

For an MSI you installed yourself, remove “Rex Server” in **Add or Remove Programs** instead.

For a zip, delete its folder and take it out of your user PATH.

WinGet leaves the zip’s folder on your user PATH, though the folder is
gone. You can take it out of your PATH by hand.

Your configuration, `%AppData%\rex\init.lua`, and Rex’s state and logs, in `%LocalAppData%\rex`, stay. Delete them to remove every trace of Rex.