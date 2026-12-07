"""Extract a painting's style profile (painting-agnostic, $0): writes export/<city>/skin/style_profile.json.

  python tools/m2_skin/extract_style_profile.py coldstart/<city> export/<city> [--crops]

Fields: L_p5 / L_p50 / L_p95 / L_mean / L_std (CIE L*), C_p50 / C_p90 (chroma), a_mean / b_mean (temperature),
dark_pct, paper_tint_rgb / _lab (dominant ground), dark_edge_ratio + has_ink_outlines (dark high-gradient pixels), plus
the auto-generated prompt conditioning text. --crops also writes the two close-up brushwork crops
(skin/brushwork_1.png, skin/brushwork_2.png) that restyle_views.py --style_lock sends with every street view.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import style_lock as SL  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city")
    ap.add_argument("bundle")
    ap.add_argument("--crops", action="store_true")
    a = ap.parse_args()
    p, painting = SL.city_profile(Path(a.city))
    p["prompt_conditioning"] = SL.style_prompt(p)
    skin = Path(a.bundle) / "skin"
    skin.mkdir(parents=True, exist_ok=True)
    (skin / "style_profile.json").write_text(json.dumps(p, indent=1, ensure_ascii=False), encoding="utf-8")
    if a.crops:
        for i, im in enumerate(SL.brushwork_crops(painting), 1):
            im.save(skin / f"brushwork_{i}.png")
    print(json.dumps({k: v for k, v in p.items() if k != "prompt_conditioning"}))


if __name__ == "__main__":
    main()
