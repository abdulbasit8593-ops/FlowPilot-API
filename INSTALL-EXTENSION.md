# Install the FlowPilot extension in Chrome

The extension lets FlowPilot work in Google Flow inside **your own Chrome**. FlowPilot no longer opens a Chrome of its own.

You do this once per computer. It takes about 2 minutes.

## What you need

- Google Chrome, signed in to Google Flow with the account you want to use.
- The cloned repository folder: `<PROJECT_DIR>`.

## Install

1. In Chrome, type `chrome://extensions` in the address bar and press Enter.
2. Top right: switch **Developer mode** on.
3. Click **Load unpacked** (top left).
4. Pick this folder and click **Select Folder**:
   `<PROJECT_DIR>\extension`
5. "FlowPilot" now shows in the list. Make sure its switch is on (blue).
6. Click the puzzle piece next to the address bar, then the pin next to **FlowPilot**. The FlowPilot button now stays in the toolbar.

**On another computer:**
- Copy (or zip) the `extension/` folder from this repository to that computer.
- At step 4, pick the unzipped folder (the one with `manifest.json` inside).
- Keep that folder; Chrome loads the extension from it.

## Start FlowPilot

1. Double-click `start_flowpilot.bat` in `<PROJECT_DIR>`. A console window opens; leave it open.
2. Within a few seconds, a new Chrome window opens with Google Flow (the **FlowPilot window**).
3. Click the FlowPilot button in the toolbar. It should say **Connected to FlowPilot**.

## Things to know

- **The yellow bar.** Chrome shows a bar saying "FlowPilot started debugging this browser". This is normal: it is how Chrome shows that FlowPilot is working. **Do not press Cancel.** If you did, click the FlowPilot button and press **Reconnect**.
- **Keep the FlowPilot window open and not minimized.** It can sit behind your other windows. Use your other Chrome windows as usual: FlowPilot only touches its own window.
- **"TEST data" or "Your data".** The FlowPilot button shows which one is in use:
  - **TEST data:** the old FlowPilot (the `Api` folder) is still running. The new one then works in a separate test folder, and your kits are not touched.
  - **Your data:** the old one is closed. The new one uses your real kits and projects.
- **Signing in, "unusual activity" and CAPTCHAs** in the FlowPilot window are for you to do, as before.
- **Pause.** The **Pause** button in the FlowPilot window stops the extension. **Reconnect** starts it again.

## Update the extension later

1. Open `chrome://extensions`.
2. Click the round arrow (Reload) on the FlowPilot card.

## Remove it

1. Open `chrome://extensions`.
2. Click **Remove** on the FlowPilot card.
