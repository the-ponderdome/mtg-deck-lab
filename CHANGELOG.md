# Changelog

## Unreleased

- Nice Deck has a public link anyone can open: https://ponderdome.tail201782.ts.net:10000
- Every page now has Magic art behind it, each credited with the card name and artist: a scenic land picked from a hand-made list (one per color plus a few landscapes) on the home, search, deck check and not-found pages, the card's own art on card pages, and the commander's art (or a land in the deck's main color) once a deck is checked.
- New look: Cinzel headings, card-frame panels with mana-color edges, gold buttons and format pills, and art banners that stay sharp on wide screens and fit an iPhone.
- Deck check synergy feedback, for Commander and 60-card formats: a synergy score from 0 to 100 with what pulls it up and down, cards that work well together (combos, commander pairs, payoffs with the cards that feed them, tribes), weak cards with one plain reason each, and cards to add with the reason they fit. All shown as card pictures.
- Commander decks are compared with EDHREC play rates for the commander, and combos come from Commander Spellbook. Both are cached on disk; when a site can't be reached the page says so and shows the rest.
- The site is now called Nice Deck.
- New project: a Magic: The Gathering card site with a deck checker.
- Card search: every card from Scryfall, searched by name as you type, with typo-friendly matches and filters for color, type, mana value, format and rules text. Results show as card pictures.
- Card pages: big picture (both faces for double-faced cards), mana cost, type, rules text, power/toughness or loyalty, legality in 14 formats, price, and role tags.
- Deck check: pick Commander, Standard, Pioneer, Modern, Legacy, Vintage or Pauper, paste a deck list (plain, Arena, Moxfield, Archidekt or MTGGoldfish text) and see the deck as pictures grouped by type.
- Deck check feedback: cards not found with "did you mean" fixes, banned and not legal cards, deck size, copy limits, restricted cards, commander colors and partner rules, mana curve, color symbols against land sources, land count, and counts of ramp, card draw, removal, board wipes, counterspells and tutors.
- `mtg-refresh` downloads Scryfall's bulk data and builds the card database; the site runs with `mtg-deck-lab`.
