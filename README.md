# Brain Viewer

A simple desktop viewer for MRI and fMRI files. It is made
for people who are not experts in FreeSurfer or similar tools: point it at a
folder, then click.

![Cortical regions on a partly inflated cortex](docs/screenshot-regions.png)

![fMRI on the fsaverage6 cortex, with the signal over time at the clicked point](docs/screenshot-fmri.png)

It reads:

- **Volumes**: NIfTI (`.nii`, `.nii.gz`) and FreeSurfer (`.mgz`, `.mgh`).
  This covers anatomy, segmentations, probability maps, masks and 4D fMRI.
- **Surfaces**: FreeSurfer surfaces (`lh.pial`, `rh.white`, `lh.inflated`, …)
  and GIfTI (`.surf.gii`).
- **Values on surfaces**: `lh.thickness`, `lh.sulc`, `lh.curv`, `.annot` atlases,
  `.label`, `.mgh`, and GIfTI `.func.gii` / `.shape.gii` / `.label.gii`.
  This includes fMRI time series on fsaverage5 / fsaverage6.

## Start it

You need [uv](https://docs.astral.sh/uv/). If it is not installed:
`curl -LsSf https://astral.sh/uv/install.sh | sh`

**Option 1 (macOS, no terminal).** Double-click `Brain Viewer.command`, then press
**Choose a folder…** in the window.

**Option 2 (terminal).** From this folder:

```bash
uv run fmri-viewer /path/to/your/data
```

**Option 3 (install once, run from anywhere):**

```bash
uv tool install /path/to/fmri-viewer
fmri-viewer /path/to/your/data
```

The viewer opens in its own window. Closing the window stops it. The folder
argument is optional; you can pick the folder with **Choose…** at the top.
Use `--browser` to open it in your web browser instead.

## Use it

- **Quick views** (left): ready-made views for one subject: anatomy, brain
  regions, tissue maps, cortical surfaces, thickness, atlases, and each fMRI run
  (as a volume or on the cortex).
- **Files** (left): browse the folder. Click a file to show it, or press **＋** to
  add it on top. File names are explained in plain words, and files that cannot
  be shown are hidden.
- **Click** the image to see the values and region names under the cross. For
  fMRI, this also plots the signal over time. Use ▶ or the slider to play the run.
- **Layers** (right): show/hide, opacity, colors and value range for each layer.
- The viewer **warns you** when you put together images from different spaces
  (subject space vs MNI template), which would not line up.

Mouse: scroll moves through slices, right-drag changes brightness/contrast,
middle-drag pans. In 3D, drag to rotate and use the *Look from* buttons. For
cortical surfaces, the *Folded / Inflated* slider sets how inflated the cortex is.

## Notes

- Everything runs on your computer. The window shows a page served by a small
  local server that only listens on `127.0.0.1` and only serves files inside the
  folder you open.
- fsaverage5/6 template surfaces are included (from nilearn's copies of the
  FreeSurfer fsaverage subjects). For data on the full fsaverage (164k points),
  the template is downloaded once from TemplateFlow into `~/.cache/fmri-viewer`.
- Drawing is done by [NiiVue](https://github.com/niivue/niivue) (BSD-2 license,
  bundled in `src/fmri_viewer/static/vendor`). Region names come from
  FreeSurfer's `FreeSurferColorLUT.txt`.

## License

MIT, see [LICENSE](LICENSE). Bundled third-party files keep their own licenses.
