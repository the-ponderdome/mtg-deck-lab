# Issues

- Synergy, Commander precons: EDHREC's numbers for a precon's commander mostly come from that precon, so nearly every precon card looks like a common pick and few weak cards show up. With EDHREC unreachable the rules alone do flag them (for example the big creatures in Bello's Animated Army).
- Synergy, plans the rules can't see yet: "big creatures" (power 4 or more), goad, graveyard hate, extra combats and a few more. Cards built for these get called weak when EDHREC can't vouch for them. New plans go in `FEATURES` and `THEMES` in `mtgdecklab/deck/themes.py`.
- Synergy, 60-card suggestions: popularity comes from Scryfall's `edhrec_rank`, which measures Commander play, so suggestions for Standard, Pioneer and Modern lean toward cards that are popular in Commander. A per-format play rate would need a source of tournament decklists.
