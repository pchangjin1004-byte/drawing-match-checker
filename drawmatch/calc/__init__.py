from .cfwall import CFWallInput, calc_cfwall
from .cpole import CPoleInput, calc_cpole
from .lwall import LWallInput, calc_lwall
from .pcbox import PCBoxInput, calc_pcbox
from .platform import PlatformInput, calc_platform
from .uflume import UFlumeInput, calc_uflume
from .vwall import VWallInput, calc_vwall
from .walkway import WalkwayInput, calc_walkway

CALCULATORS = {
    "lwall": (LWallInput, calc_lwall),
    "uflume": (UFlumeInput, calc_uflume),
    "pcbox": (PCBoxInput, calc_pcbox),
    "vwall": (VWallInput, calc_vwall),
    "cpole": (CPoleInput, calc_cpole),
    "walkway": (WalkwayInput, calc_walkway),
    "platform": (PlatformInput, calc_platform),
    "cfwall": (CFWallInput, calc_cfwall),
}
