# References Mac Settings

This page lists every setting in Rex for Mac and where to find it. Anything tagged [Bleeding Edge](/rex/docs/reference/mac-settings#setting-app-version-update-channel) is on that update channel and not yet in Preview.

## Integrations

### Coding Agents

Teach Claude Code, Codex, OpenCode and Pi how to use Rex. In Settings > Integrations > Coding Agents.

| Setting | Description |
| --- | --- |
| Integrate with available agents | Installs a Rex skill and session hooks for supported agents. |

### Agent Behavior

Choose what Rex tells coding agents running in its terminals. In Settings > Integrations > Agent Behavior.

| Setting | Description |
| --- | --- |
| Let agents name sessions | Let agents label the session after the task they’re working on. Shown while Integrate with available agents is on. |

## Notifications

### In-App Notifications

Choose where floating notifications appear in the window. In Settings > Notifications > In-App Notifications.

| Setting | Description |
| --- | --- |
| Notification position | Click a position in the window diagram to place notifications at the top or bottom, aligned left, center, or right. |

### Program Activity

Independently configure tab indicators, system notifications, Dock badges, and sounds for program activity. In Settings > Notifications > Program Activity.

| Setting | Description |
| --- | --- |
| Show activity in tabs | Show working dots, progress pies, and needs-attention dots and messages on tabs when a program in them reports its status. |
| Include idle processes in activity | Keep tabs whose programs report that they’re idle in the Activity filter and popup, even after you’ve seen them. |
| Animate blocked tabs | Bounce the icon and scroll the message on tabs whose program is blocked or failed. Turn it off to keep only the badge. |
| Show system notifications | Send a macOS notification when a program reports a status while Rex is in the background, independently of tab indicators. Clicking it opens the program’s tab. |
| Badge Dock icon | Show on Rex’s Dock icon how many tabs have a program that’s blocked, failed, or finished that you haven’t seen. |
| Play sounds | Play a sound when a program in a tab is blocked, reports an error, or finishes. |
| Sound volume | Set how loud the blocked, error, and done sounds play, from quieter to louder than the default. |
| Working | Enable or disable all activity for working programs, or configure their tab indicators, notifications, Dock badges, and sounds individually. |
| Blocked | Enable or disable all activity for programs waiting for you, or configure their tab indicators, notifications, Dock badges, and sounds individually. |
| Error | Enable or disable all activity for programs reporting errors, or configure their tab indicators, notifications, Dock badges, and sounds individually. |
| Done | Enable or disable all activity for finished programs, or configure their tab indicators, notifications, Dock badges, and sounds individually. |

### System Notifications

Choose whether terminal programs can send native macOS notifications, and see the ones Rex sends for Tailscale. In Settings > Notifications > System Notifications.

| Setting | Description |
| --- | --- |
| Terminal notifications | Let programs send native notifications with OSC 9 or OSC 777. |
| Tailscale sign-in | A native notification when Rex needs you to sign in to Tailscale. |
| Tailscale device approval | A native notification when a tailnet administrator must approve this Mac. |
| Tailscale failures | A native notification when Tailscale stops or reports an error. |

## Server

### Rex Server

Manage the local server, compatibility, and diagnostics. In Settings > Server > Rex Server.

| Setting | Description |
| --- | --- |
| Server status | See whether the local server is running and for how long, with version and API details in its info popover. |
| Compatibility | When an update, compatibility issue, or pending settings change is detected, see the discrepancy and update or restart the server when appropriate. |

### Remote Address

Check serving progress, copy the address, or pair another device. In Settings > Server > Remote Address.

| Setting | Description |
| --- | --- |
| Remote Address | Check serving progress and certificate readiness, retry, copy the address, or pair a device using its QR code. |

### Server Version

See the server’s version and whether it works with this app, and install another. In Settings > Server > Server Version.

| Setting | Description |
| --- | --- |
| Installed | See which Rex Server is running and whether this app can use all of it. Its info button chooses the server channel. |

### Tailscale

Connect Rex to your tailnet and control who can access it. In Settings > Server > Tailscale.

| Setting | Description |
| --- | --- |
| Serve over Tailscale | Enable or disable access to Rex over your tailnet. |
| Preferred Hostname | Choose this Mac’s Tailscale hostname while serving. The assigned address may differ. |
| Limit access to your Tailscale account | Restrict callers to your account or allow tailnet members. |
| Tags | See this device’s Tailscale tags. Sign out and back in to change them. |
| Control Server | See which control server this device signs in with. Sign out and back in to change it. |
| Sign in to Tailscale | Check your account and sign-out progress, configure a hostname and sign in, reopen or cancel enrollment, turn off serving while signed out, or sign out. |

## Interface

### Appearance

Choose the color scheme, interface materials, and theme tint. In Settings > Interface > Appearance.

| Setting | Description |
| --- | --- |
| Color scheme | Select a live Auto, Light, or Dark material preview. Auto follows the system appearance. |
| Interface style | Preview Glass or Classic materials with the current theme tint and select a surface style. |
| Tint with theme | Apply the selected theme’s colors to interface surfaces. |

### Advanced Customization

Turn on window transparency, blur, and the inactive appearance choice, or use the built-in styles. Opens from Advanced customization under Appearance. In Settings > Interface > Advanced Customization.

| Setting | Description |
| --- | --- |
| Enable advanced customization | Apply the window background and inactive window choices, or turn them off to use the built-in styles. |

### Override Window Appearance

Choose how much of the desktop shows through windows, how strongly it blurs, its saturation and brightness, and whether windows change when inactive. Opens from Advanced customization under Appearance. In Settings > Interface > Override Window Appearance.

| Setting | Description |
| --- | --- |
| Window transparency | Let the desktop show through window and pane backgrounds while their edges stay. |
| Background blur | Set how strongly the desktop behind a window blurs, from sharp to twice the system blur. |
| Background saturation | Set how vivid the desktop looks behind a window, from gray to twice the system’s, at any blur. |
| Background brightness | Lighten or darken the desktop behind a window, at any blur. |
| Use system appearance when inactive | Restyle a window while another window or app is active, or keep its active look. |

### Appearance Effects

Turn the specular highlights on the edges of windows, tabs, and panes on or off. Opens from Advanced customization under Appearance. In Settings > Interface > Appearance Effects.

| Setting | Description |
| --- | --- |
| Specular highlights | Ambient light at the edge of tabs, panes and windows, or turn it off. |

Choose the toolbar layout and whether the toolbar always shows or shows on hover. In Settings > Interface > Toolbar.

| Setting | Description |
| --- | --- |
| Toolbar layout | Place the toolbar and its tabs Above or Below the panes, or on the Left or Right of the window. |
| Toolbar behavior | Always show the toolbar, Show on hover: hide the tab bar, or the sidebar’s title row, until the pointer reaches the top of the window, or keep it Hidden until Reveal Toolbar. |

### Tab icons

Choose how many pane icons tabs show, and how tab and shell icons are colored. Opens from Customize tabs under Toolbar. In Settings > Interface > Tab icons.

| Setting | Description |
| --- | --- |
| Use color for tab icons | Show colored icons Always, For active panes, For active tabs, or Never. |
| Shell icon theme | Choose Default artwork, Use theme for background and foreground colors, or Use theme accent for accents. |
| Show tab icons | Show zero to three pane icons in vertical tabs, or up to five in horizontal tabs. |

### Tab behavior

Choose whether horizontal tabs fill the tab bar. Opens from Customize tabs under Toolbar. In Settings > Interface > Tab behavior.

| Setting | Description |
| --- | --- |
| Tabs fill available space | Applies to horizontal tabs: expand tabs equally to fill the bar, showing backgrounds only for two or more tabs. |

### Panes

Adjust pane spacing and headers. In Settings > Interface > Panes.

| Setting | Description |
| --- | --- |
| Pane style | Choose Comfortable or Compact pane surfaces and spacing. |
| Pane header behavior | Show the title and controls above each pane: Always show, Show on hover, or Hidden. |

### Window

Available with sidebar toolbar layouts: choose whether the sidebar resizes the window, which swipe shows or hides it, and the size of its text. In Settings > Interface > Window.

| Setting | Description |
| --- | --- |
| Sidebar text size | Available with vertical tabs: set the size of session and tab titles in the sidebar, or follow the Sidebar icon size in System Settings. |
| Preserve width when resizing sidebar | Available with vertical tabs: resize panes when showing or hiding the sidebar, keeping the window width unchanged. |
| Use a gesture to toggle the sidebar | Available with vertical tabs: choose whether a swipe or an Option-swipe shows or hides the sidebar, or turn the gesture off. Hold the ⌥ key to scroll content sideways instead. |

### Padding

Set the space between a pane’s edges and its terminal text, and whether a program’s colors fill it. Opens from Customize panes under Interface › Panes. In Settings > Interface > Padding.

| Setting | Description |
| --- | --- |
| Padding X | Set the space to the left and right of the terminal text. |
| Padding Y | Set the space below the terminal text, and above it when pane headers are hidden. |
| Fill with program colors | Let a full-screen program color the padding Off, Automatic, or Always. |
| Include pane header | Color the pane header to match the program too, while the padding fills. |

### Active Pane

Highlight the edges of the active pane. Opens from Customize panes under Interface › Panes. In Settings > Interface > Active Pane.

| Setting | Description |
| --- | --- |
| Highlight active pane edges | Highlight the edges of the focused pane, following focus. |
| Highlight color | Draw the highlight in the accent, a terminal palette color, or the terminal text color. |
| Highlight opacity | Set how strongly the highlight draws. |
| Animate active pane highlight | Fade the highlight to the newly focused pane, move it there, or switch it at once. |

### Inactive Panes

Set how opaque unfocused panes draw. Opens from Customize panes under Interface › Panes. In Settings > Interface > Inactive Panes.

| Setting | Description |
| --- | --- |
| Content opacity | Set how opaque the content of unfocused panes draws. |
| Surface opacity | Set how strongly the surface of unfocused panes draws. |

### Splits & Focus

Balance a tab’s splits and let focus follow the pointer. Opens from Customize panes under Interface › Panes. In Settings > Interface > Splits & Focus.

| Setting | Description |
| --- | --- |
| Autobalance splits | Evenly resize a tab’s panes when one opens or closes, keeping dividers you drag. |
| Focus follows mouse | Focus a pane by moving the pointer over it, without clicking. |

### Floating Windows

Choose where a tab keeps its minimized floating windows. Opens from Customize panes under Interface › Panes. In Settings > Interface > Floating Windows.

| Setting | Description |
| --- | --- |
| Minimized floating windows | Pick the corner of a tab where minimized floating windows line up, or drag them there. |

### Keyboard and Trackpad

Turn Vim motions in list search fields and trackpad gestures for panes and the sidebar on or off. In Settings > Interface > Keyboard and Trackpad.

| Setting | Description |
| --- | --- |
| Vim motions in list search fields | ⌃J and ⌃K move the highlight in the command palette and pickers. Off, ⌃K deletes to the end of the line. |
| Use trackpad gestures | Spread two fingers over a pane to zoom it and pinch them to restore it, and swipe to show or hide the sidebar. |

### Animation

Choose how panes move, open, and close. In Settings > Interface > Animation.

| Setting | Description |
| --- | --- |
| Animation style | Choose Snappy, Natural, or Off for pane motion, the active border, and showing or hiding the sidebar. Off while Reduce Motion is on. |

### Quick Terminal

Record the quick terminal’s shortcut, choose its host, and whether it hides when focus is lost. In Settings > Interface > Quick Terminal.

| Setting | Description |
| --- | --- |
| Shortcut | Record keys that show the quick terminal from any app, or hide it. |
| Host | Open the quick terminal’s session on This Mac or a remote host. |
| Close when focus is lost | Hide the quick terminal when you click another window, or keep it on top. |

### Quick Terminal Window

Choose the display the quick terminal opens on, who can see it, and how it looks. In Settings > Interface > Quick Terminal Window.

| Setting | Description |
| --- | --- |
| Open on | Open the quick terminal on the display with the mouse, the active window, or the menu bar. |
| Toolbar | Always show the quick terminal’s traffic lights and pane header, show them on hover, or hide them. |
| Pin to | Open the quick terminal against the top, left, right, or bottom edge. |
| Width | Set how much of the display’s width a pinned quick terminal takes. |
| Height | Set how much of the display’s height a pinned quick terminal takes. |
| Hide during screen sharing | Leave the quick terminal out of screen sharing, recordings, and screenshots. |
| Style | Match the workspace windows’ panes, or give the quick terminal its own look. |
| Pane style | Give the quick terminal comfortable or compact panes of its own. |
| Transparency | Set how much of the theme’s tint over the quick terminal’s blur fades. |

## General

### App Version

Check for, download, and install Rex.app updates, and choose how they arrive. In Settings > General > App Version.

| Setting | Description |
| --- | --- |
| Software Update | See whether Rex is up to date, check for updates, and download or install one. |
| Update Channel | Choose Stable, Preview, or Snapshot updates. Its info button sets whether updates download and install on their own. |

### Client Info

Choose how this Mac appears to Rex Servers and the command line. In Settings > General > Client Info.

| Setting | Description |
| --- | --- |
| Label | Name this Mac in client lists and for targeting it from rex commands. |
| Remote Control | Let Rex and other clients perform actions in this app. |

### App Icon

Customize Rex’s app icon and Dock and menu bar icon visibility. In Settings > General > App Icon.

| Setting | Description |
| --- | --- |
| App Icon | Choose Rexie, the Dynamic default icon, or one of the Alternates: Bright, Twilight, Vibe, Shell, or Spookie. |
| Show app icon | Show Rex’s icon in the Dock and menu bar, the Dock only, or the menu bar only while no window is open. |

### Launch

Choose whether Rex opens workspace windows at startup. In Settings > General > Launch.

| Setting | Description |
| --- | --- |
| Show window on launch | Automatically open workspace windows when Rex launches. |

## Themes

### Light Mode

Select the theme palette used in light appearance. In Settings > Themes > Light Mode.

| Setting | Description |
| --- | --- |
| Light theme | Choose a custom, default, or built-in palette used in light mode. |
| Use extended theme palette | Use the theme’s colors 16–255 in light mode, or xterm’s standard palette when off. |

### Dark Mode

Select the theme palette used in dark appearance. In Settings > Themes > Dark Mode.

| Setting | Description |
| --- | --- |
| Dark theme | Choose a custom, default, or built-in palette used in dark mode. |
| Use extended theme palette | Use the theme’s colors 16–255 in dark mode, or xterm’s standard palette when off. |

### Import Theme

Add a Ghostty or iTerm palette to your custom themes. In Settings > Themes > Import Theme.

## Terminal

### Typography

Preview and choose the terminal font, style, size, weight, and line height. In Settings > Terminal > Typography.

| Setting | Description |
| --- | --- |
| Terminal font | Browse monospaced or all installed fonts to choose the terminal typeface. |
| Font size | Adjust terminal text size in points. |
| Font style | Choose an installed face of the terminal font, such as Light or Book. |
| Font weight | Adjust the stroke weight of a variable terminal font. |
| Line height | Add or remove space between terminal lines. |

### Advanced Font Settings

Adjust character spacing, ligatures, bold and italic, their faces, synthesized styles, smoothing, and fallback fonts. Opens from Advanced font settings under Typography. In Settings > Terminal > Advanced Font Settings.

| Setting | Description |
| --- | --- |
| Character spacing | Tighten or widen terminal character spacing in pixels or percent. |
| Ligatures | Join characters like -> and != into single symbols. |
| Render bold and italic | Draw bold and italic text, only one of them, or neither. |
| Bold face | Choose the face of the terminal font that draws bold text. |
| Italic face | Choose the face of the terminal font that draws italic text. |
| Bold italic face | Choose the face of the terminal font that draws bold italic text. |
| Force bold and italic styles | Use faux bold and italic rendering for fonts without native styles. Shown only for such fonts. |
| Font smoothing | Smooth the edges of terminal text. |
| Fallback fonts | Choose fonts, in order, for characters the terminal font doesn’t have. |

### Colors

Control terminal text colors and readability. In Settings > Terminal > Colors.

| Setting | Description |
| --- | --- |
| Improve text contrast | Adjust low-contrast text against its background; included when using the theme palette. |
| Force theme palette for text | Map RGB and extended text colors to the nearest theme color, then correct contrast. |
| Use Display P3 color space | Read theme and program colors as Display P3, like Ghostty’s window-colorspace. |

### Cursor

Preview and adjust the terminal cursor shape, blinking, and shader effect. In Settings > Terminal > Cursor.

| Setting | Description |
| --- | --- |
| Blink speed | Choose Off, Slow, Normal, Fast, or Custom to edit the blink interval. |
| Blink interval | Set the time between cursor blinks in milliseconds when Blink speed is Custom. |
| Cursor style | Choose a block, bar, or underline cursor. |
| Force style | Ignore application requests to change cursor shape. |
| Cursor shaders | Draw a trail shader, such as Warp, Comet, or Blaze, behind terminal cursors. |
| Shader | With Cursor shaders on, choose the effect they draw, such as Warp, Comet, or Blaze. |

### Keyboard

Show key sequence hints and choose how modifier keys behave in terminal input. In Settings > Terminal > Keyboard.

| Setting | Description |
| --- | --- |
| Show key sequence hints | Show the keys that can come next after the first key of a sequence, such as a tmux-style prefix. |
| Option key | Choose whether the Option key sends Alt or types special characters. |

Choose how trackpad and Magic Mouse scrolling move through terminal history. In Settings > Terminal > Scrolling.

| Setting | Description |
| --- | --- |
| Smooth scrolling | Move through terminal history by pixels instead of whole lines. |

### Resizing

Choose how terminal text follows a pane as it changes size. In Settings > Terminal > Resizing.

| Setting | Description |
| --- | --- |
| Smooth terminal resizing | Reflow terminal text on the frame a pane changes size, without waiting for the server. |

### Selection

Preview selection colors and corners, and customize copying with its animation. In Settings > Terminal > Selection.

| Setting | Description |
| --- | --- |
| Copy on selection | Automatically copy selected terminal text to the clipboard. |
| Play animation on copy | Shine across the selection to confirm each copy. |
| Selection foreground | Choose the text color inside a selection. |
| Selection background | Choose the fill color behind selected text. |
| Rounded corners | Round the corners of terminal text selections. |

### Links

Choose whether terminal links that launch other apps ask first. In Settings > Terminal > Links.

| Setting | Description |
| --- | --- |
| Links that open apps | Ask before, always, or never open links such as ssh:// that launch another app. |
| Trusted links | Review and remove the links you chose to always open, once Always Open adds one. |

### Integrated Path Browser

Choose what Insert Path lists when it types a path at the cursor. In Settings > Terminal > Integrated Path Browser.

| Setting | Description |
| --- | --- |
| Show recently used paths | List the paths you chose most recently first, shared by every session on a host. |

### Titles

Choose how terminal tabs and pane headers are named. In Settings > Terminal > Titles.

| Setting | Description |
| --- | --- |
| Prefer generated titles | Show the running program and its directory instead of titles that shells set. |

### Shell

Choose the command run when a new local terminal opens. In Settings > Terminal > Shell.

| Setting | Description |
| --- | --- |
| Startup command | Set the executable and arguments, or leave empty for the default login shell. |

## Remote Hosts

### Remote hosts

Add, reorder, and manage remote Rex hosts, view connection status, disconnect hosts you aren’t using, answer SSH questions, retry connection failures, and forward ports. In Settings > Remote Hosts > Remote hosts.

### Install Rex on Other Devices

Get Rex for iPhone and iPad, or set up a server on another machine. In Settings > Remote Hosts > Install Rex on Other Devices.

| Setting | Description |
| --- | --- |
| Use on iOS and iPadOS | Scan a QR code to get Rex for iPhone and iPad from the App Store. |
| Set up a new server | Open the installation guide for macOS, Linux, and Windows. |

### SSH

Choose how ssh reaches ssh:// hosts, including the SSH agent it asks for keys, such as Secretive or 1Password. In Settings > Remote Hosts > SSH.

| Setting | Description |
| --- | --- |
| SSH agent | Where ssh finds keys for ssh:// hosts: the macOS agent, an agent on this Mac, or a custom socket. |
| SSH agent socket | The path of a custom agent’s socket. |
| SSH agent status | Whether the chosen agent answers, and how many keys it holds. |

Reveal settings for development and debugging. In Settings > Developer.

| Setting | Description |
| --- | --- |
| Developer Mode | Show experiment, local API, and web-client origin settings. |

### Experimental Features

Try features that aren’t finished when Developer Mode is enabled. In Settings > Developer > Experimental Features.

| Setting | Description |
| --- | --- |
| Terminal anchoring | Pin terminal text to the top or the bottom of each pane. |
| New quick switcher | Open one list of every session, block, and reporting process from Go to Anything. |
| Advanced appearance | Customize window transparency, blur, and inactive appearance. |

### Local API

Inspect the local server’s API endpoint when Developer Mode is enabled. In Settings > Developer > Local API.

| Setting | Description |
| --- | --- |
| Local API URL | View and copy the local server endpoint when Developer Mode is enabled. |

### Web Client Origins

Manage browser origins allowed to open Rex WebSocket streams. In Settings > Developer > Web Client Origins.

| Setting | Description |
| --- | --- |
| Allowed origins | Review the permitted origins and remove custom entries. |
| Origin pattern | Enter a browser origin or wildcard subdomain to allow after restarting Rex. |