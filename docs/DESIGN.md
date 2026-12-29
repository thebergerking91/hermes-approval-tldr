# Design principles

How the approval card should read on each surface. The technical design and its history are in the
root [DESIGN.md](../DESIGN.md), and §4.6 and §4.7 there are the binding contract. If this page and
that contract disagree, the contract wins and this page needs fixing.

Principles marked *(inferred)* were worked out from the code and past decisions, not stated by the
maintainer.

## Principles

1. **Use Hermes' own card.** We add words to it. We do not draw our own.
2. **Verdict where the eye lands first.** On Desktop the first line is the label and the risk. The
   maintainer chose summary first, command last.
3. **When space runs out, cut the explanation, not the verdict.** The risk line is what a hurried
   reader needs most. The terminal does not meet this yet, see "Known gaps".
4. **Never let the summary look like the command.** In the Desktop box, where both share one field,
   only the plugin draws the `── command ──` divider, and look-alikes in the AI's text are flattened.
   Elsewhere the command has its own field.
5. **Keep Hermes' reason.** "Flagged as: ..." stays next to the summary where the card has room for it,
   because it is a fact and the summary is a guess. The Desktop card has no place for it.
6. **Three risk words: LOW, MEDIUM, HIGH.** They stay in English in every language so they can be
   recognized *(reason inferred)*. A missing verdict shows as UNKNOWN, never as LOW.
7. **Failures speak plainly.** "AI summary unavailable — read the command carefully." It says what is
   missing and what to do. No error codes on the card.

## Surfaces

| Surface | Where the summary goes | Limit | Why |
|---|---|---|---|
| Desktop | In the command box, above the command | 60 words (`desktop_max_words`) | The card hides the description, and the box shows about 7 lines |
| Telegram | In "Why it was flagged" | 480 characters after HTML escaping | Hermes cuts at 500 |
| Discord | Same as Telegram | 280 characters after escaping | Hermes cuts at 300 |
| Terminal | In the description line of the approval panel | 90 words (`max_words`) | The panel wraps text, and shows at most about 10 rows |
| Unknown | In both places | Both limits | Better twice than not at all |

## Known gaps

- **Desktop:** a long explanation can push the command below the visible part of the box. The README
  tells people to scroll, and `desktop_max_words` makes the explanation shorter.
- **Terminal:** Hermes cuts a long description from the end, which is where the risk is. In a small
  window a long summary can lose its risk line. A lower `max_words` helps. Putting the risk first would fix it.

## Wording

Write for someone who has never opened a terminal. "Deletes the folder and everything in it", not
"recursively unlinks". Never tell the reader to approve or deny.

## Before changing a card

Look at it. Run the `verify` skill with `--show` for the terminal, and ask for a real capture for
Telegram or Desktop. Update the example in the README if the card changed.
