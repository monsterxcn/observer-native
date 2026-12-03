"""Original Observer model files, kept separate even when their names match."""

from collections import namedtuple


Profile = namedtuple("Profile", "key label release folder revision")
PROFILES = (
    Profile("phase2-2mw", "龙源电气二代2MW变频器技改", "V2.4.1", "ObserverV2.4.1", "2.0"),
    Profile("phase3-2mw", "龙源电气三代2MW变频器", "V2.3.1b", "ObserverV2.3.1b", "2.0"),
    Profile("phase3-15mw", "日立换型龙源电气1.5MW变频器", "V2.2", "Observer15_V2.2", "3.15"),
    Profile("sishui-2mw", "ABB换型龙源电气2MW变频器", "V2.1 Sishui", "Observer20_V2.1Sishui", "3.20"),
)

# The same models also ship in folders carrying the plant description; both
# spellings appear in the wild, so look for either.
LEGACY = {
    "phase2-2mw": ("Observer V2.4.1（二期2MW）",),
    "phase3-2mw": ("Observer V2.3.1 b（三期2MW）",),
    "phase3-15mw": ("Observer15_V2.2（三期1.5MW）",),
    "sishui-2mw": ("Observer20_V2.1Sishui（2024年HG06等陆续换型）",),
}


def _squash(name):
    return "".join(name.split()).lower()


def profile_dir(root, profile):
    """Locate one model's folder: packaged key, shipped name, or a longer variant."""
    root = root
    for candidate in [root / profile.key, root / profile.folder]:
        if candidate.is_dir():
            return candidate
    for name in LEGACY.get(profile.key, ()):
        candidate = root / name
        if candidate.is_dir():
            return candidate
    wanted = _squash(profile.folder)
    try:
        entries = sorted(root.iterdir())
    except OSError:
        entries = []
    for path in entries:
        if not path.is_dir():
            continue
        name = _squash(path.name)
        if name.startswith(wanted) or wanted.startswith(name):
            return path
    return root / profile.folder


def device_file(root, profile, side):
    return profile_dir(root, profile) / "devices" / "{}_v{}.dev".format(side, profile.revision)


def profiles_for(description):
    """Model profiles that define the announced device, newest revision first."""
    description = description.lower()
    side = "inu" if description.startswith("inu_") else "afe"
    return [profile for profile in PROFILES
            if description == "{}_v{}".format(side, profile.revision)]


def side_of(description):
    return "inu" if description.lower().startswith("inu_") else "afe"
