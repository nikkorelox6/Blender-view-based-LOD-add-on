# Blender-view-based-LOD-add-on

# ViewLOD

View-dependent levels of detail (LODs) for Blender. ViewLOD reduces scene geometry according to what your viewports and cameras actually see, without touching your original objects.

> **Status: work in progress (Milestone 2).** Expect bugs and breaking changes. Try it on a copy of your .blend file.

## How it works

1. Generate LODs for the mesh objects in your scene using Blender’s Decimate modifier.
2. Pick one view, or several.
3. Each object gets a LOD based on how large it appears, or how far it is, from those views.
4. Originals are hidden and the LODs shown. Restore them at any time.

With multiple views, the most demanding view decides each object’s detail.

## Default LOD levels

| Level | Triangles | Use |
| --- | --- | --- |
| LOD0 | 100% | Close-up |
| LOD1 | 50% | Near |
| LOD2 | 20% | Mid |
| LOD3 | 5% | Far or off-screen |

## Roadmap

- [x] **M1:** Design
- [ ] **M2:** Decimate LODs, single and multi-view selection, hide and restore *(in progress)*
- [ ] **M3:** Appearance-driven optimization of one object
- [ ] **M4:** Batch optimization with multi-view sampling
- [ ] **M5:** Polish, documentation and installable extension

## Planned: appearance-driven optimization

After decimation, ViewLOD aims to adjust vertex positions and material textures so each LOD looks closer to its original, based on:

> Hasselgren, Munkberg, Lehtinen, Aittala and Laine. [*Appearance-Driven Automatic 3D Model Simplification*](https://arxiv.org/abs/2104.03989). EGSR 2021.

Sampling training cameras around your chosen views is this project’s own extension of the method. **This part is not implemented yet.**

## Requirements

- Blender 5.2 LTS
- Windows
- For the planned optimizer: an NVIDIA GPU, CUDA PyTorch and [nvdiffrast](https://github.com/NVlabs/nvdiffrast) in a separate Python environment

## Installation

No packaged release yet. Installation steps will be added when there is one.

## Limitations

- Hidden originals stay in the .blend file and still use system memory.
- Planned to be skipped at first: armature and shape-key meshes, particles, hair and linked library data. The optimizer will also skip transparent and volumetric materials.

## Sample Image

- Before the Decimate Addon (2032 MB Peak Use, 28.68 sec. render time)
<img width="1919" height="1034" alt="image" src="https://github.com/user-attachments/assets/b095492f-74ff-4285-b8e5-f01d743cac42" />

- After the Decimate Addon (Stock Settings, Aggressive LODs, 1238 MB Peak Use, 24.32 sec. render time)
<img width="1919" height="1034" alt="image" src="https://github.com/user-attachments/assets/cb424be3-ffe0-45fb-a9fb-8d60dd4a6b1c" />

- After the Decimate Addon (Modified Settings, used 0.50 Ratio for LOD1 to LOD3, 1417 MB Peak Use, 23.16 sec. render time)
<img width="1919" height="1032" alt="image" src="https://github.com/user-attachments/assets/26ba7a9f-c048-402e-9e70-8945a3d719e4" />

## License

To be decided. NVIDIA’s nvdiffrast and nvdiffmodeling have their own license terms, which apply separately. No NVIDIA code is bundled.
