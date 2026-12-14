// Checkout page: sends the loan request and shows the receipt.

export async function submitCheckout(isbn, memberId) {
  const response = await fetch("/api/loans", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ isbn, memberId }),
  });
  if (!response.ok) {
    throw new Error("The loan was refused");
  }
  return response.json();
}

export function renderReceipt(loan, container) {
  const dueDate = new Date(loan.due).toLocaleDateString();
  container.textContent = `Borrowed ${loan.isbn}. Please bring it back by ${dueDate}.`;
  container.classList.add("receipt");
}

export function debounce(callback, waitMs) {
  // Run the callback only after the calls have stopped for waitMs.
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => callback(...args), waitMs);
  };
}
