# References iOS Settings

This page lists every setting in Rex for iOS and where to find it.

## General

Choose how this device appears to Rex servers, allow remote control, and pick the app icon. In Settings > General.

| Setting | Description |
| --- | --- |
| Label | Client Info · Choose how this device appears to Rex servers and the command line. |
| Remote Control | Client Info · Let Rex and other clients perform actions in this app. |
| App Icon | App Icon · Choose Rexie, Bright, Twilight, Vibe, Shell, or Spookie for the Home Screen. |

## Interface

Choose the color scheme, theme tint, panes, and how panes move. In Settings > Interface.

| Setting | Description |
| --- | --- |
| Color Scheme | Appearance · Use Auto, Light, or Dark appearance. |
| Tint with Theme | Appearance · Match terminal colors or use standard iOS colors. |
| Match Program Backgrounds | Panes · Color the screen with a full-screen program’s background. |

## Themes

Choose the terminal colors for each appearance. In Settings > Themes.

| Setting | Description |
| --- | --- |
| Light Theme | Light Mode · Choose a terminal palette for light appearance. |
| Dark Theme | Dark Mode · Choose a terminal palette for dark appearance. |
| Custom Themes | Add a new light or dark theme, duplicate one, or import one from Ghostty or iTerm, and edit or delete a custom theme from its menu. |

## Terminal

Configure the font, text colors, cursor, scrolling, resizing, and titles. In Settings > Terminal.

| Setting | Description |
| --- | --- |
| Terminal Font | Typography · Choose the terminal’s font family. |
| Font Size | Typography · Set the size of terminal text on this device. |
| Improve Text Contrast | Colors · Adjust low-contrast text against its background; included when forcing the theme palette. |
| Force Theme Palette for Text | Colors · Map RGB and extended text colors to the nearest theme color, then correct contrast. |
| Cursor Style | Cursor · Choose a block, bar, or underline cursor. |
| Blink Speed | Cursor · Make the cursor blink slowly, normally, quickly, or not at all. |
| Force Style | Cursor · Keep your cursor style when programs ask for another. |
| Smooth Scrolling | Scrolling · Move through history smoothly instead of a line at a time. |
| Smooth Terminal Resizing | Resizing · Reflow text as soon as a terminal changes size. |
| Prefer Generated Titles | Titles · Show the running program and its directory instead of shell titles. |

## Keyboard

Configure the on-screen keyboard, a hardware keyboard’s key repeat, and the key bar. In Settings > Keyboard.

| Setting | Description |
| --- | --- |
| Autocorrect | On-Screen Keyboard · Let the keyboard correct and predict words. |
| Keep Keyboard Open | On-Screen Keyboard · Open the keyboard again when you come back to a terminal. |
| Open Keyboard Manually | On-Screen Keyboard · Leave the keyboard closed when you tap a terminal; open it from the keyboard button. |
| Key Repeat | Hardware Keyboard · Repeat a key you hold down on a hardware keyboard. |
| Delay Until Repeat | Hardware Keyboard · How long to hold a key before it starts repeating. |
| Key Repeat Interval | Hardware Keyboard · How quickly a held key repeats. |
| Repeat Held Letters | Hardware Keyboard · Repeat a held letter instead of showing its accents. |
| Key Bar Layout | Key Bar · Arrange, hide, and reorder the key bar’s built-in keys. |
| Shortcut Groups | Key Bar · Add Control shortcuts, function keys, and your own. |
| Characters | Choose the punctuation keys. |
| Use Symbols | Key Bar · Show symbols instead of abbreviated key names. |
| Repeat Delay | Joystick · How long to hold the joystick before it repeats. |
| Up and Down Interval | Joystick · How quickly a held up or down arrow repeats. |
| Left and Right Interval | Joystick · How quickly a held left or right arrow repeats. |
| Haptic Feedback | Key Bar · Feel a light tap when pressing key bar buttons. |
| Command Palette | Key Bar · Learn how to open commands and use modifier keys. |

## Remote Hosts

Manage saved hosts, their connections, port forwards, and the shell each one starts. In Settings > Remote Hosts.

| Setting | Description |
| --- | --- |
| SSH Key | Create or import the key Rex logs in to ssh:// hosts with, and the host keys it trusts. |

## Tailscale

Sign in to Rex’s built-in Tailscale to reach tailnet hosts without the Tailscale app, see its account and connection, or sign out. In Settings > Tailscale.

| Setting | Description |
| --- | --- |
| Use Built-in Tailscale | Once signed in, turn Rex’s built-in Tailscale off or back on. |
| Use This Device’s VPN | Connect the built-in Tailscale through another VPN or proxy app when one is on, instead of around it. |
| Control Server | See which control server the built-in Tailscale signs in with, such as Headscale. Sign out and back in to change it. |
| Preferred Hostname | Choose the name the built-in Tailscale asks for, used to generate its Tailscale address. |

## Developer Mode

Developer · Show advanced settings for networking and the terminal. In Settings > Developer Mode.

| Setting | Description |
| --- | --- |
| Network Diagnostics | With Developer Mode on, float the network path and host connections over the screen. |
| Cursor Shaders | Cursor · With Developer Mode on, draw a trail shader, such as Warp, Comet, or Blaze, behind the cursor. |

## About

About · See the app’s version and device, and copy them for a bug report. In Settings > About.

## Debug

Debug · Pick the Activity row layout, inspect the hub, and export the log. In Settings > Debug.

| Setting | Description |
| --- | --- |
| Activity Row Layout | Activity Rows · Choose how the sessions list lays out a tab’s row while it shows Activity. |
| Waiting Cover | Waiting Cover · Force a connecting, reconnecting, or failed state onto every terminal. |
| Hub | Hub · See each server’s connection and count the hub’s sessions and demands. |
| Export Log | Log · Export the log, add a mark, and copy debug info. |