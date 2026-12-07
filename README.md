# omamove

Move your Omarchy setup to a new computer in minutes: your apps, plugins,
theme, bar, keybindings, touchpad settings and config. No accounts, no cloud,
no USB stick. The new computer shows a code, you type it on the old one, and
the setup goes straight across your own network.

```
new computer    click omamove → Receive a setup      shows  K7QF-2MXP-9D4T-TWZ8
old computer    click omamove → Send this setup      type the code
new computer    review what will change → Apply
```

> **Pre-release.** Tested on a handful of machines so far, and not yet in the
> Omarchy plugin marketplace.

## Install

On both computers:

```bash
omarchy plugin add https://github.com/elwoodradley/omarchy-omamove.git --enable
```

That adds a paper-plane icon to the bar; the first time, it flies in from the
terminal so you can see where it landed. Once a move has finished the icon
steps aside, since you will not need it again for a while:
`omamove stage show` brings it back, and `omarchy-shell omamove open` opens
the panel without it. Requirements, all shipped with
Omarchy: `python3` (standard library only), `openssl`, `gum`, `pacman`, and
`yay` for AUR apps.

## Use

1. **On the new computer**, click the icon and choose **Receive a setup**. It
   asks for your password (to let the other computer connect, and later to
   install apps) and shows a 16-character code.
2. **On the computer you already use**, click the icon, choose **Send this
   setup**, and type the code. It finds the new computer by itself.
3. **Back on the new computer**, read the short summary and choose Apply.
   Apps install, plugins are added (Omarchy shows its own warning for each
   third-party plugin), and your look and config are put in place.

The same from a terminal: `omamove receive` and `omamove send`.

### What moves

- **Apps:** the packages you installed yourself, from the repos and the AUR.
- **Plugins:** the third-party plugins you have turned on, by their git
  address. Ones you turned off stay behind.
- **Look:** every theme you installed, the one in use, and your font. A theme
  that only exists on your computer is copied; one installed from git is
  fetched again from the same place.
- **Browser extensions:** the list of extensions you installed from the
  browser's own store, for Chromium, Chrome, Brave, Brave Origin, Edge,
  Firefox and Zen. The same browser on the new computer downloads each one
  fresh the next time it starts, so they arrive with default settings and
  signed out. In Firefox and Zen this is done with the browser's policy file,
  so the settings page says the browser is "managed by your organization" and
  those add-ons can be turned off but not removed until you take them out of
  that file.
- **Defaults:** your default browser, terminal and editor (the ones
  `omarchy default` knows), and your login shell if it is bash, fish, zsh or
  nushell and is installed on the new computer.
- **Bar:** the same widgets in the same places, and the same plugins on.
- **Config you changed:** files you never touched are left as the new
  computer's Omarchy ships them.
- **Config:** `.bashrc`, starship, terminal configs, Hyprland keybindings,
  look-and-feel and input (touchpad, gestures, keyboard), btop, lazygit,
  fastfetch, fish (`~/.config/fish`, except `fish_variables`), ble.sh and
  `.zshrc`.

### What stays

- **Passwords, SSH keys, tokens, logins, keyrings and browser profiles.** They
  are refused by path and by file name, and config files that look like they
  hold a token or password are left out and named, even if you ask for them.
  That includes bookmarks, history and each extension's settings and login:
  they live in the same folder as your cookies and saved passwords. Sign in
  to your browser's own sync to bring those over.
- **Your documents and other files.** This moves a setup, not your data.
- **Anything tied to the hardware:** drivers, kernels, firmware, microcode,
  the bootloader, monitor layout, and everything Omarchy installs itself.

### Undo

Every file the new computer already had is backed up before it is replaced.

```bash
omamove undo
```

puts them back, and prints the commands to remove the apps and plugins that
were added if you want those gone too.

### Other ways to carry it

| Situation | Do this |
|---|---|
| Both computers are in your Tailscale network | Nothing extra: the sender also checks your own online Tailscale computers |
| Different networks otherwise | The sender asks for the new computer's address, which is shown under the code (or `omamove send --host <address>`) |
| No network at all | `omamove send --file setup.tar.gz`, carry the file over, then `omamove receive --file setup.tar.gz` |

A setup file is not encrypted or signed: keep it to yourself.

### Trying someone else's setup

A setup installs apps and replaces shell and desktop config, so applying a
stranger's is like running a stranger's install script. Look first:

```bash
omamove review their-setup.tar.gz
```

lists every app (AUR ones separately), every plugin and theme with the address
it comes from, every browser extension, every file, and the lines in those
files that fetch or run something. It changes nothing. It also writes the
whole thing to a folder your coding agent can read.

`omamove review --agent their-setup.tar.gz` also opens your default Omarchy
coding agent on that folder with the question already asked. Both choices,
"Look closer first" and "Ask <agent> to check it", are offered before Apply
whenever you receive a setup.

Claude Code and Codex are started read-only: they can read the files and look
things up but cannot run or change anything. Other agents are started the
ordinary way, where they ask before acting, with the question on your
clipboard to paste. Treat the answer as advice: an agent can miss things, and
a hostile setup can try to talk it round.

### Options

Nothing needs configuring. If you want to change what is sent, create
`~/.config/omamove/options.toml` on the sending computer:

```toml
extra_files = ["~/.config/hypr/autostart.lua"]   # more files or folders under your home
skip_packages = ["steam"]                        # apps to leave behind
include_hardware = false                         # true also sends drivers and kernels
```

## How pairing keeps it private

See [SECURITY.md](SECURITY.md) for the full account. In short:

- The connection is ordinary TLS 1.3. There is no home-made cryptography.
- The first 12 characters of the code identify the new computer's one-time
  key, so nothing else on the network can pose as it. The last 4 are a secret
  the sender must know, so nothing else can push a setup to it. Three wrong
  tries end the pairing.
- The new computer listens only while it is showing the code, takes one
  setup, and stops. The firewall is opened for that one port and closed again.
- Nothing is sent anywhere except to the other computer.
- A received setup is checked entry by entry before it is shown, and nothing
  changes until you choose Apply on the computer that is being changed.

## Known limits

- When the two computers run different Omarchy versions, your changes to an
  Omarchy config file are merged into the new computer's version of it. Where
  you and Omarchy changed the same lines, yours are kept and the summary names
  the file. Files Omarchy does not ship a default for (`.bashrc`, fish) are
  still replaced whole. `omamove undo` is the way back.
- Finding the new computer by itself works on one local network of up to about
  4,000 addresses, and among your own Tailscale computers. Otherwise it asks
  for the address.
- IPv4 only.

## Tests

```bash
tests/test_omamove.py     # pairing over TLS, hostile setups, capture, apply and undo
node tests/model.test.js  # the panel's parsing
```

## Update or remove

```bash
omarchy plugin update io.github.elwoodradley.omamove --yes && omarchy restart shell
omarchy plugin remove io.github.elwoodradley.omamove
```

Removing the plugin leaves `~/.local/share/omamove` (backups) and the
`~/.local/bin/omamove` link; delete them if you no longer want them.

MIT licensed. Not affiliated with Omarchy or 37signals.
