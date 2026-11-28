"""Bake a seamless original pigment/grain texture. Red is longitudinal wood fibre,
green is paper tooth, blue is a pooled wash. No reference pixels are used."""
from pathlib import Path
import numpy as np
from PIL import Image
rng = np.random.default_rng(74119)
n = 512
y, x = np.mgrid[:n,:n]/n

def noise(cols, rows):
    field = rng.normal(0, 1, (rows, cols))
    px, py = x*cols, y*rows
    ix, iy = px.astype(int),py.astype(int)
    a,b = px%1,py%1
    a,b = a*a*(3-2*a),b*b*(3-2*b)
    return ((1-a)*field[iy,ix]+a*field[iy,(ix+1)%cols])*(1-b)+((1-a)*field[(iy+1)%rows,ix]+a*field[(iy+1)%rows,(ix+1)%cols])*b

warp = .009*np.sin(2*np.pi*(2*y+x)) + .007*noise(6,3)
for kx,ky in [(.31,.24),(.76,.79),(.12,.93)]:
    dx=(x-kx+.5)%1-.5
    dy=(y-ky+.5)%1-.5
    warp += .57*dx*np.exp(-((dx/.071)**2+(dy/.15)**2))
fibre = np.sin(2*np.pi*(39*(x+warp)+.54*noise(9,3)))
thread = noise(147,8); wood = .52+.12*fibre+.1*thread+.11*noise(15,4)-.19*(fibre>.89)
paper = .52+.18*noise(137,92)+.1*rng.normal(size=(n,n))
wash = .5+.15*noise(5,5)+.12*noise(11,7)+.075*noise(30,23)
out=Path(__file__).resolve().parents[1]/"art/market_grain.png"
Image.fromarray((np.clip(np.stack([wood,paper,wash],axis=-1),0,1)*255).astype(np.uint8)).save(out)

