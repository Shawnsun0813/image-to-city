"""Print a colour-calibration report (coldstart/tools/city.gd --calib=<json>)."""
import json
import sys

r = json.load(open(sys.argv[1]))
print('lit worst err /255:', r['worst_lit_err_255'],
      ' shadow/lit value ratio:', r['shadow_to_lit_value_min'], '-', r['shadow_to_lit_value_max'])
for c in r['cards']:
    extra = f"  s/l={c['shadow_to_lit_value']}" if 'shadow_to_lit_value' in c else ''
    print(f"{c['spec']} {c['variant']:9} ndl={c['ndl']:+.2f} {c['rendered']} err={c['max_channel_err_255']:5} "
          f"hue {c['hue_spec']:>4}->{c['hue_rendered']:<4} sat {c['sat_spec']}->{c['sat_rendered']} "
          f"val {c['val_spec']}->{c['val_rendered']}{extra}")
