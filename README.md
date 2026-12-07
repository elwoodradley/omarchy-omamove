# omamove

**Move your whole Omarchy setup to a new computer in a few minutes.**

![The omamove comet landing on the bar icon](docs/comet.gif)

Some people buy one computer and use it until it dies. This plugin is not for
them. It is for those of us who "just want to see what the new Framework is
like", who have a desktop, two laptops and a suspicious number of open
marketplace tabs, and who then spend the first evening with every new machine
installing the same forty apps, the same nine plugins and the same keybindings,
one by one, from memory.

omamove was built to make that evening disappear. The new computer shows a
code, you type it on the one you already use, and your apps, plugins, themes,
bar, keybindings, browser extensions and config go straight across your own
network. No accounts, no cloud, no USB stick, no list of things to remember.

```
new computer    omamove → Receive a setup      shows  K7QF-2MXP-9D4T-TWZ8
old computer    omamove → Send this setup      type the code
new computer    read what will change → Apply
```

> **Pre-release.** It has moved real setups between real machines, but only a
> handful so far, and it is not yet in the Omarchy plugin marketplace. It has
> had one partial independent security review; see [SECURITY.md](SECURITY.md).

## Install

On both computers:

```bash
omarchy plugin add https://github.com/elwoodradley/omarchy-omamove.git --enable
```

A paper-plane icon flies into the bar. Once a move has finished the icon steps
aside, since you will not need it again until the next computer arrives
(`omamove stage show` brings it back).

Everything it needs ships with Omarchy: `python3` (standard library only),
`openssl`, `git`, `gum`, `pacman`, and `yay` for AUR apps.

## Use

![The panel: send or receive, what moves, and a card per computer](docs/panel.png)

1. **On the new computer**, click the icon and choose **Receive a setup** (or
   run `omamove receive`). It asks for your password, to let the other
   computer connect and later to install apps, and shows a code.

   ![The pairing code](docs/code.png)

2. **On the computer you already use**, choose **Send this setup** (or run
   `omamove send`) and type the code. It finds the new computer by itself on
   your local network or among your own Tailscale machines.
3. **Back on the new computer**, read the summary and choose **Apply**. Apps
   install, themes download, plugins are added (Omarchy shows its own warning
   for each third-party plugin), and your look and config are put in place.

   ![Themes downloading](docs/themes.png)

Log out and back in, open your browser so it can fetch its extensions, and the
new computer is yours.

## What moves

- **Apps:** the packages you installed yourself, from the repos and the AUR.
- **Plugins:** the third-party plugins you have turned on, by their git
  address. Ones you turned off stay behind.
- **Themes:** every theme you installed, the one in use, and your font. A
  theme that only exists on your computer is copied; one installed from git is
  fetched again from the same place.
- **Bar:** the same widgets in the same places.
- **Config you changed:** `.bashrc`, starship, terminal configs, Hyprland
  keybindings, look-and-feel and input (touchpad, gestures, keyboard), btop,
  lazygit, fastfetch, fish, ble.sh and `.zshrc`. Files you never touched are
  left as the new computer's Omarchy ships them. When the two computers run
  different Omarchy versions, your changes are merged into the newer defaults
  instead of overwriting them.
- **Defaults:** your default browser, terminal and editor, and your login
  shell if it is bash, fish, zsh or nushell.
- **Browser extensions:** the list of extensions you installed from the
  browser's own store, for Chromium, Chrome, Brave, Brave Origin, Edge,
  Firefox and Zen. The same browser on the new computer downloads each one
  fresh, so they arrive with default settings and signed out.

## What stays

- **Passwords, SSH keys, tokens, logins, keyrings and browser profiles.** They
  are refused by path and by file name, and config files that look like they
  hold a token or password are left out and named. Bookmarks, history and each
  extension's settings live in the same folder as your cookies, so they stay
  too: sign in to your browser's own sync for those.
- **Your documents and other files.** This moves a setup, not your data.
- **Anything tied to the hardware:** drivers, kernels, firmware, microcode,
  the bootloader, monitor layout, and everything Omarchy installs itself. The
  new machine keeps what is right for it.

## Undo

Every file the new computer already had is backed up before it is replaced.

```bash
omamove undo
```

puts them back, including the browser extension files it wrote outside your
home folder, and prints the commands to remove the apps, plugins and themes
that were added if you want those gone too. A browser file that someone has
edited since the move is left alone and named instead.

## Other ways to carry it

| Situation | Do this |
|---|---|
| Same Wi-Fi or cable network | Nothing extra |
| Both computers are in your Tailscale network | Nothing extra |
| Different networks otherwise | The sender asks for the new computer's address, which is shown under the code (or `omamove send --host <address>`) |
| No network at all | `omamove send --file setup.tar.gz`, carry the file over, then `omamove receive --file setup.tar.gz` |

A setup file is not encrypted or signed: keep it to yourself.

## Trying someone else's setup

A setup installs apps and replaces shell and desktop config, so applying a
stranger's is like running a stranger's install script. Look first:

```bash
omamove review their-setup.tar.gz
```

lists every app (AUR ones separately), every plugin and theme with the address
it comes from, every browser extension, every file, and the lines in those
files that fetch or run something. It changes nothing.

```bash
omamove review --agent their-setup.tar.gz
```

also opens your default Omarchy coding agent on it with the question already
asked. Claude Code and Codex are started read-only: they can read the files
and look things up but cannot run or change anything. Other agents are started
the ordinary way, with the question on your clipboard to paste.

Both choices, **Look closer first** and **Ask your agent to check it**, are
offered before Apply whenever you receive a setup. Treat an agent's answer as
advice: it can miss things, and a hostile setup can try to talk it round.

## Options

Nothing needs configuring. To change what is sent, create
`~/.config/omamove/options.toml` on the sending computer:

```toml
extra_files = ["~/.config/hypr/autostart.lua"]   # more files or folders under your home
skip_packages = ["steam"]                        # apps to leave behind
include_hardware = false                         # true also sends drivers and kernels
```

## How pairing keeps it private

[SECURITY.md](SECURITY.md) has the full account, including what a received
setup can and cannot do. In short:

- The connection is ordinary TLS 1.3. There is no home-made cryptography.
- The first 12 characters of the code identify the new computer's one-time
  key, so nothing else on the network can pose as it. The last 4 are a secret
  the sender must know, so nothing else can push a setup to it. Three wrong
  tries end the pairing.
- The new computer listens only while it is showing the code, takes one setup,
  and stops. The firewall is opened for that one port and closed again.
- Nothing is sent anywhere except to the other computer.
- A received setup is checked entry by entry, and nothing changes until you
  choose Apply on the computer that is being changed.

## Known limits

- Where you and a newer Omarchy changed the same lines of a config file, yours
  are kept and the summary names the file. Files Omarchy ships no default for
  (`.bashrc`, fish) are replaced whole, with a backup.
- Settings of third-party bar widgets do not travel; the widgets arrive with
  their defaults.
- In Firefox and Zen, extensions are pre-installed with the browser's policy
  file, so the settings page says the browser is "managed by your
  organization", and those add-ons can be turned off but not removed until
  you take them out of that file.
- Finding the new computer by itself covers one local network of up to about
  4,000 addresses and your own Tailscale machines. IPv4 only.

## Tests

```bash
tests/test_omamove.py     # pairing over TLS, hostile setups, capture, merge, apply and undo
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
