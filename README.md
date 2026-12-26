# HDR Stream Check

**Moonlight says HDR is on, but the game looks too dark?** HDR Stream Check is a read-only Linux diagnostic for one possible cause. Run it on the **Sunshine host** while the affected game or desktop is on screen. It checks whether the GPU applies a brightness curve after the point where screen capture may read the image.

[Download the latest release](https://github.com/chasefkss-creator/hdr-stream-check/releases/latest) · [Try the KDE setting without installing anything](#try-the-kde-workaround) · [MIT license](LICENSE)

![Example terminal session showing a possible mismatch and a clear result after changing the KDE color preference. Both results are simulated.](demo.png)

## Quick start

Download the ZIP from the release, extract it, then open a terminal in the folder containing `hdr_check.py`. To preview both outcomes without checking a display, run `python3 hdr_check.py --demo`.

To check your displays, use Python 3.9 or newer and the `modetest` utility from libdrm. The package is [libdrm](https://archlinux.org/packages/extra/x86_64/libdrm/files/) on Arch Linux and [libdrm-tests](https://packages.debian.org/trixie/amd64/libdrm-tests/filelist) on Debian. Run as your normal desktop user with access to the graphics device. No Python packages or administrator privileges are required.

```sh
python3 hdr_check.py
python3 hdr_check.py --output DP-2
python3 hdr_check.py --output DP-2 --json
```

The first command lists active displays. Replace `DP-2` with the connector Sunshine captures. If two GPUs use the same name, include the card prefix shown in the list, such as `card1/DP-2`.

| Result | Meaning |
| --- | --- |
| `possible_mismatch` | The display signals PQ HDR and uses a non-linear or channel-specific gamma table. Capture may miss that correction. |
| `clear` | The display signals PQ HDR and the gamma table is empty or effectively unchanged. Other causes of dim video remain possible. |
| `not_pq` | The output does not signal PQ HDR. Check the host display mode and the client's HDR setting. |
| `unknown` | The driver or tool did not expose enough information to draw a conclusion. |

JSON reports contain `outputs` and `warnings`. Exit code 0 means a report is available, including when it flags a possible mismatch. Code 1 means no matching active output was readable. Code 2 covers an ambiguous selector, invalid arguments or a missing utility.

## What we observed

On KDE Plasma 6.8.4 with an AMD GPU, Sunshine's KMS capture and Moonlight, the HDR output used a 4,096-entry gamma table in performance mode. KWin could leave the final conversion to PQ for the display hardware. Reading the image earlier and interpreting it as PQ can make ordinary whites and midtones look very dark.

Switching the streaming output to **Prefer accuracy** cleared the hardware gamma table while keeping PQ HDR active. [KWin’s color pipeline](https://github.com/KDE/kwin/blob/v6.8.4/src/backends/drm/drm_output.cpp#L773-L828) shows how this setting moves the conversion into compositing. Our picture improved after this change and adjustments to the game's HDR settings. The test didn't isolate how much each adjustment helped. A [Bazzite user reported a similar issue and workaround](https://github.com/ublue-os/bazzite/issues/2326).

## Try the KDE workaround

The diagnostic never changes settings. To test the workaround manually, run `kscreen-doctor -o` and note the original **Color power preference** for the streaming display. If you already prefer accuracy, leave it selected. On supported Plasma versions, choose **Prefer accuracy** (sometimes labeled **Prefer color accuracy**) for that display in Display Configuration, or use the command below. Use the connector name alone, without the card prefix.

```sh
kscreen-doctor output.DP-2.colorPowerTradeoff.preferAccuracy
python3 hdr_check.py --output DP-2
```

Check the preference again with `kscreen-doctor -o`. If your version lacks [this setting](https://github.com/KDE/libkscreen/blob/v6.8.4/src/doctor/doctor.cpp#L461-L467), skip the command. Reconnect Moonlight and compare the same scene before changing game brightness. Accuracy mode may increase GPU work. To undo the change, restore the original preference. If it was **Prefer efficiency and performance**, run

```sh
kscreen-doctor output.DP-2.colorPowerTradeoff.preferEfficiency
```

## Limits and privacy

A modified table is a clue. [Night Light](https://github.com/KDE/kwin/blob/v6.8.4/src/backends/drm/drm_output.cpp#L745-L752) and display calibration can also change it. Fullscreen games may use a different display path from the desktop. This check cannot measure TV brightness, inspect the encoded stream or confirm HDR at the client.

The tool queries local DRM display metadata using `modetest`. It keeps raw output in memory and reports only display identifiers, resolution, transfer function, gamma status and warnings. It captures no images, writes no logs and makes no network requests.

Run the tests without a GPU or a live stream using `python3 -m unittest -v`.
