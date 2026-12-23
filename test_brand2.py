import sys
sys.path.insert(0, r"C:\Users\HP\ClipForge\backend")
from sharkyclips.edit import brand
print("active_presets:", brand.active_presets())
print("active_preset:", brand.active_preset())
print("card_seconds:", brand.card_seconds(brand.active_preset()))