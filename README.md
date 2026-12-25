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

## License

To be decided. NVIDIA’s nvdiffrast and nvdiffmodeling have their own license terms, which apply separately. No NVIDIA code is bundled.
