// Search box with suggestions as the member types.
import { debounce } from "./checkout.js";

export class SearchBox {
  constructor(input, list) {
    this.input = input;
    this.list = list;
    this.input.addEventListener("input", debounce(() => this.onInput(), 250));
  }

  async onInput() {
    const text = this.input.value.trim();
    if (text.length < 2) {
      this.list.replaceChildren();
      return;
    }
    const titles = await this.fetchSuggestions(text);
    this.list.replaceChildren(...titles.map((title) => new Option(title)));
  }

  async fetchSuggestions(text) {
    const response = await fetch(`/api/catalog?q=${encodeURIComponent(text)}`);
    const books = await response.json();
    return books.slice(0, 8).map((book) => book.title);
  }
}
