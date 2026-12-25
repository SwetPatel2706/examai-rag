# Frontend to-do / known follow-ups

## Open

- **Icon names in accessible names**: icon spans hold their ligature text, so a
  screen reader announces "person_add Add user". They need `aria-hidden="true"`,
  ideally through one shared `Icon` component.
- **Icon font** loads from Google Fonts. Icons stay blank without internet access
  (the layout no longer shifts). Self-hosting would fix that for offline demos.

## Done

- ~~Resources: "Filter by Teacher" lists only the selected course's teachers~~
- ~~Sidebar: Home stayed highlighted on other pages~~
