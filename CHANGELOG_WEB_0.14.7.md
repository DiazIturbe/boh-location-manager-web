# Web 0.14.7

- Corrected mobile-fixture map interaction so Side 1 and Side 2 are independent click targets.
- Applied the two-sided interaction consistently to Find Product, Scan & Update and Locations.
- Increased the scan-map face controls' interaction priority to prevent one half from blocking the other.
- Forced the compartment grid to refresh its face context when the user changes sides without changing fixtures.
- Preserved the physical convention: Side 2 is shown on the left and Side 1 on the right.

No database schema, assignment, catalogue or scan-history changes are included.
