"""Procedural iris designs in normalized polar coordinates.

Each design returns two coverage masks: dark pigment and luminous accents.
The renderer handles lighting, projection, and the pupil separately.
"""

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Eye:
    name: str
    family: str
    color: tuple[float, float, float]
    pupil: float
    geometry: tuple = ()


RED = (0.98, 0.055, 0.085)
PURPLE = (0.69, 0.46, 1.0)
GOLD = (1.0, 0.64, 0.14)
BLUE = (0.22, 0.66, 1.0)

EYES = {
    "dormant": Eye("Dormant Crimson Eye", "base", (0.88, 0.24, 0.15), .29),
    "tomoe1": Eye("Single Tomoe Sharingan", "sharingan", RED, .23, (("ring", .61, .026), ("comma", 1, .61, .12))),
    "tomoe2": Eye("Two Tomoe Sharingan", "sharingan", RED, .23, (("ring", .61, .026), ("comma", 2, .61, .12))),
    "tomoe3": Eye("Three Tomoe Sharingan", "sharingan", RED, .23, (("ring", .61, .026), ("comma", 3, .61, .12))),
    "ms_itachi": Eye("Mangekyo · Itachi", "mangekyo", RED, .18, (("blade", 3, 1.52, .43),)),
    "ms_kakashi": Eye("Mangekyo · Kakashi / Obito", "mangekyo", RED, .12, (("ring", .35, .057), ("blade", 3, -1.04, .52))),
    "ms_madara": Eye("Mangekyo · Madara", "mangekyo", RED, .18, (("ring", .61, .027), ("node", 3, .61, .19, .066))),
    "ms_izuna": Eye("Mangekyo · Izuna", "mangekyo", RED, .2, (("blade", 3, .03, .27), ("arc", 3, .83, .055, .52))),
    "ms_sasuke": Eye("Mangekyo · Sasuke", "mangekyo", RED, .14, (("petal", 6, .48, .32),)),
    "ms_shisui": Eye("Mangekyo · Shisui", "mangekyo", RED, .15, (("blade", 4, -1.30, .51),)),
    "ms_indra": Eye("Mangekyo · Indra", "mangekyo", RED, .19, (("blade", 1, 8.0, .21), ("ring", .86, .052))),
    "ms_shin": Eye("Mangekyo · Shin", "mangekyo", RED, .31, (("petal", 3, .43, .34), ("arc", 3, .90, .028, .37))),
    "ms_sarada": Eye("Mangekyo · Sarada", "mangekyo", RED, .14, (("ring", .39, .045), ("blade", 8, .05, .24))),
    "ems_madara": Eye("Eternal Mangekyo · Madara", "mangekyo", RED, .17, (("blade", 3, .07, .25), ("node", 3, .66, .18, .061), ("arc", 3, .89, .046, .40))),
    "ems_sasuke": Eye("Eternal Mangekyo · Sasuke", "mangekyo", RED, .16, (("petal", 6, .54, .27), ("blade", 3, .87, .38))),
    "ms_naka": Eye("Mangekyo · Naka", "mangekyo", RED, .16, (("blade", 3, 2.05, 1.35), ("ring", .88, .048))),
    "ms_baru": Eye("Mangekyo · Baru", "mangekyo", RED, .17, (("polygon", 3, .53, .067), ("arc", 3, .83, .061, .69))),
    "ms_rai": Eye("Mangekyo · Rai", "mangekyo", RED, .15, (("blade", 6, 1.86, .36),)),
    "ms_naori": Eye("Mangekyo · Naori", "mangekyo", RED, .19, (("petal", 3, .53, .27), ("node", 3, .80, .092, .037))),
    "ms_fugaku": Eye("Mangekyo · Fugaku", "mangekyo", RED, .16, (("blade", 3, -.70, .67), ("arc", 3, .84, .065, .50), ("ring", .49, .028))),
    "rinnegan": Eye("Rinnegan", "rinnegan", PURPLE, .11, (("ripples", 5, .030),)),
    "sasuke_rinnegan": Eye("Sasuke’s Rinnegan", "rinnegan", (.63, .32, 1.0), .1, (("ripples", 5, .024), ("comma", 3, .42, .080), ("comma", 3, .70, .079))),
    "rinne_sharingan": Eye("Rinne Sharingan", "rinnegan", RED, .13, (("ripples", 4, .024), ("comma", 3, .41, .088), ("comma", 6, .74, .077))),
    "momo_red_rinn": Eye("Momoshiki · Red Rinnegan", "rinnegan", (1.0, .10, .21), .15, (("ripples", 4, .042),)),
    "momo_gold_rinn": Eye("Momoshiki · Golden Rinnegan", "rinnegan", GOLD, .10, (("ripples", 6, .023), ("halo", .40, .055))),
    "ura_red_rinn": Eye("Urashiki · Red Rinnegan", "rinnegan", (.94, .13, .35), .13, (("ripples", 5, .026), ("comma", 6, .65, .083))),
    "ura_blue_rinn": Eye("Urashiki · Blue Rinnegan", "rinnegan", BLUE, .12, (("ripples", 4, .038), ("halo", .82, .041))),
    "byakugan": Eye("Byakugan", "otsutsuki", (.82, .77, 1.0), .07, (("halo", .78, .071),)),
    "gold_byakugan": Eye("Momoshiki · Golden Byakugan", "otsutsuki", (1.0, .78, .34), .10, (("halo", .40, .034), ("halo", .88, .047))),
    "tenseigan": Eye("Tenseigan", "otsutsuki", (.31, .83, 1.0), .13, (("corona", 12, .62, .14), ("halo", .84, .047))),
    "kokugan": Eye("Kokugan", "otsutsuki", GOLD, .13, (("blade", 8, .0, .50), ("polygon", 4, .60, .042))),
    "jogan": Eye("Jogan", "otsutsuki", (.41, .83, 1.0), .17, (("halo", .84, .095), ("ring", .31, .039))),
    "senrigan": Eye("Senrigan", "otsutsuki", (.36, .73, 1.0), .21, (("crescent", .31, .67), ("corona", 7, .86, .063))),
    "ranmaru": Eye("Ranmaru’s Kekkei Genkai", "kekkei", (1.0, .18, .28), .18, (("halo", .58, .16),)),
    "shion": Eye("Shion’s Dojutsu", "kekkei", (.83, .48, 1.0), .10, (("polygon", 6, .52, .058), ("corona", 6, .65, .22))),
    "yome": Eye("Yome’s Dojutsu", "kekkei", (1.0, .39, .15), .46, (("halo", .57, .065), ("arc", 3, .84, .026, .64))),
    "ketsuryugan": Eye("Ketsuryugan", "kekkei", (.93, .13, .37), 0.0, (("slit", .59, .12), ("halo", .78, .061))),
}

PACKS = {
    "all": tuple(EYES),
    "evolution": (
        "dormant", "tomoe1", "tomoe2", "tomoe3", "ms_itachi", "ms_shisui",
        "ms_kakashi", "ems_sasuke", "ems_madara", "rinnegan", "sasuke_rinnegan",
        "rinne_sharingan", "byakugan", "tenseigan", "kokugan", "jogan", "senrigan",
    ),
    "sharingan": tuple(key for key, eye in EYES.items() if eye.family in {"base", "sharingan", "mangekyo"}),
    "rinnegan": tuple(key for key, eye in EYES.items() if eye.family == "rinnegan"),
    "otsutsuki": tuple(key for key, eye in EYES.items() if eye.family == "otsutsuki"),
}


def stroke(distance, width, edge=.032):
    """Antialias a shape represented by an unsigned distance to its center."""
    return np.clip((width + edge - np.abs(distance)) / edge, 0.0, 1.0)


def sector(theta, count):
    period = 2 * np.pi / count
    return (theta + period / 2) % period - period / 2


def pattern(eye, radius, theta):
    """Return pigment and accent coverage for the given iris coordinates."""
    dark = np.zeros_like(radius)
    light = np.zeros_like(radius)
    for kind, *p in eye.geometry:
        if kind in {"ring", "halo"}:
            center, width = p
            band = stroke(radius - center, width)
            if kind == "halo":
                light = np.maximum(light, band)
            else:
                dark = np.maximum(dark, band)
        elif kind == "ripples":
            count, width = p
            spacing = .77 / count
            phase = (radius - .19 + spacing / 2) % spacing - spacing / 2
            dark = np.maximum(dark, stroke(phase, width, .024) * (radius > .15))
            light = np.maximum(light, stroke(phase - width - .018, .011) * .45)
        elif kind in {"comma", "node"}:
            count, center, size, *hole = p
            angle = sector(theta, count)
            x = radius * np.cos(angle) - center
            y = radius * np.sin(angle)
            distance = np.hypot(x, y)
            ink = stroke(distance, size)
            if kind == "comma":
                curl = np.hypot(x + size * 1.15, y + size * .40)
                tail = stroke(curl - size * 1.25, size * .42 * np.clip(1 + y / (.44 + size), 0, 1))
                ink = np.maximum(ink, tail * (y < size * .18) * (x > -size * 1.12))
            else:
                ink *= 1 - stroke(distance, hole[0])
            dark = np.maximum(dark, ink)
        elif kind == "blade":
            count, sweep, width = p
            angle = sector(theta + sweep * np.maximum(radius - .20, 0) ** 1.26, count)
            taper = np.clip((1.02 - radius) * 2.5, .20, 1.0)
            dark = np.maximum(dark, stroke(angle * radius, width * taper * .34) * (radius < .98))
        elif kind in {"petal", "corona"}:
            count, center, length = p
            angle = sector(theta, count)
            tangent = radius * np.sin(angle)
            normal = radius * np.cos(angle) - center
            petals = stroke(np.hypot(normal / length, tangent / (.10 + length * .22)), .93, .12)
            if kind == "corona":
                light = np.maximum(light, petals)
            else:
                dark = np.maximum(dark, petals)
        elif kind == "arc":
            count, center, width, span = p
            arc = stroke(radius - center, width) * np.clip((span - abs(sector(theta, count))) * 17, 0, 1)
            dark = np.maximum(dark, arc)
        elif kind == "polygon":
            sides, center, width = p
            edge = radius * np.cos(sector(theta + .26, sides))
            dark = np.maximum(dark, stroke(edge - center, width))
        elif kind == "crescent":
            shift, rim = p
            x, y = radius * np.cos(theta), radius * np.sin(theta)
            outer = stroke(np.hypot(x + shift / 2, y), rim)
            inner = stroke(np.hypot(x - shift / 2, y), rim * .88)
            light = np.maximum(light, outer * (1 - inner))
        elif kind == "slit":
            length, height = p
            slit = np.hypot(radius * np.cos(theta) / length, radius * np.sin(theta) / height)
            dark = np.maximum(dark, stroke(slit, .95, .12))
    return dark, light
