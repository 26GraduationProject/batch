# Offline legacy reference

Source: 26GraduationProject/teams@0d3c2945ea487db95f1468a22a922b8af8db3cbf, AI_code.

- features.py: recommender/features.py, only import changed to relative pure scoring module.
- dataset.py: Dataset and build_events from recommender/data.py. DB loaders, environment and MySQL imports excluded.
- scoring.py: pure multipliers_from_rows and constants from pipeline/cluster_scoring.py.
- image_url.py: utils/image_url.py, unchanged.

The server's original features.py, data.py and recommend.py hashes matched that pinned source during the 2026-11-10 read-only check. No training or DB-loading module is imported. numpy/lightgbm are required only for the explicit trusted cache export command. New profile ranking/selection is a separate policy, not a reproduction of legacy final feed ordering.
