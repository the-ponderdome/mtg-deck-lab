# Changelog

## Unreleased

- The home page has a big banner with Magic land art (Misty Rainforest by Shelly Wan).
- Deck check synergy feedback, for Commander and 60-card formats: a synergy score from 0 to 100 with what pulls it up and down, cards that work well together (combos, commander pairs, payoffs with the cards that feed them, tribes), weak cards with one plain reason each, and cards to add with the reason they fit. All shown as card pictures.
- Commander decks are compared with EDHREC play rates for the commander, and combos come from Commander Spellbook. Both are cached on disk; when a site can't be reached the page says so and shows the rest.
- The site is now called Nice Deck.
- New project: a Magic: The Gathering card site with a deck checker.
- Card search: every card from Scryfall, searched by name as you type, with typo-friendly matches and filters for color, type, mana value, format and rules text. Results show as card pictures.
- Card pages: big picture (both faces for double-faced cards), mana cost, type, rules text, power/toughness or loyalty, legality in 14 formats, price, and role tags.
- Deck check: pick Commander, Standard, Pioneer, Modern, Legacy, Vintage or Pauper, paste a deck list (plain, Arena, Moxfield, Archidekt or MTGGoldfish text) and see the deck as pictures grouped by type.
- Deck check feedback: cards not found with "did you mean" fixes, banned and not legal cards, deck size, copy limits, restricted cards, commander colors and partner rules, mana curve, color symbols against land sources, land count, and counts of ramp, card draw, removal, board wipes, counterspells and tutors.
- `mtg-refresh` downloads Scryfall's bulk data and builds the card database; the site runs with `mtg-deck-lab`.
