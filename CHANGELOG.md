# Changelog

## Unreleased

- The site is now called Let Me Check That Deck.
- New project: a Magic: The Gathering card site with a deck checker.
- Card search: every card from Scryfall, searched by name as you type, with typo-friendly matches and filters for color, type, mana value, format and rules text. Results show as card pictures.
- Card pages: big picture (both faces for double-faced cards), mana cost, type, rules text, power/toughness or loyalty, legality in 14 formats, price, and role tags.
- Deck check: pick Commander, Standard, Pioneer, Modern, Legacy, Vintage or Pauper, paste a deck list (plain, Arena, Moxfield, Archidekt or MTGGoldfish text) and see the deck as pictures grouped by type.
- Deck check feedback: cards not found with "did you mean" fixes, banned and not legal cards, deck size, copy limits, restricted cards, commander colors and partner rules, mana curve, color symbols against land sources, land count, and counts of ramp, card draw, removal, board wipes, counterspells and tutors.
- `mtg-refresh` downloads Scryfall's bulk data and builds the card database; the site runs with `mtg-deck-lab`.
