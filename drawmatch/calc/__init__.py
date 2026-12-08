from .lwall import LWallInput, calc_lwall
from .uflume import UFlumeInput, calc_uflume

CALCULATORS = {
    "lwall": (LWallInput, calc_lwall),
    "uflume": (UFlumeInput, calc_uflume),
}
