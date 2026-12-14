# Lendwell

Lendwell is a small lending system for a community library.
Members borrow books, bring them back, and pay a fee when they are late.

## Running it

Install the Python packages, set the environment variables listed in
`library/config.py`, then start the server with `python -m library`.
The web pages in `web/static` talk to the server over JSON.

## Project layout

- `library/` holds the server code: loans, fines, inventory, search, accounts.
- `web/static/` holds the browser scripts for the checkout page and the search box.
- `deploy/` holds the container settings.
