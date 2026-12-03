# Installation

**Rex for macOS and iOS, and the Linux, FreeBSD and Windows server, are
available to everyone. Rex for Windows is in alpha and available to testers
who enroll. See Discord for enrollment instructions.**

We’re working on a Rex client for Linux, which isn’t available yet.

## macOS

![](/rex/docs/rex-app-icon.png)

Rex for macOS

Stable release · macOS 15.0+

## iOS

![](/rex/docs/rex-app-icon.png)

Rex for iPhone and iPad

iOS 18+

QR 

Scan with your iPhone or iPad’s camera to get Rex on the App Store.

[App Store↗](https://apps.apple.com/us/app/rex-by-superlogical/id6813649254)

## Windows

![](/rex/docs/rex-icon-windows.png)

Rex for Windows

In alpha with testers who enroll in Discord

Already testing? [Log in with Discord](/rex/docs/auth/login?returnTo=%2Frex%2Fdocs%2Finstallation) to download.

```
curl -fsSL https://pkgs.superlogical.com/rex/install.sh | sh
```

The script adds the Rex repository to your package manager and installs Rex,
so updates arrive with your system’s. To set up the repository yourself, or
to install with Nix, see

[Installing on Linux](/rex/docs/linux/installation#install).

```
fetch -o - https://pkgs.superlogical.com/rex/install.sh | sh
```

Run it as root. It adds the Rex repository to pkg and installs Rex, so `pkg upgrade` updates it. To set up the repository yourself, see

[Installing on FreeBSD](/rex/docs/freebsd/installation#install).

```
winget source add --name rex --arg https://pkgs.superlogical.com/rex/winget --type Microsoft.Rest --explicit
winget install Superlogical.RexServer --source rex --installer-type msi
```