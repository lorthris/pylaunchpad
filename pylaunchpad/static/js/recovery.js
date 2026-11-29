const recoveryToken = location.hash.slice(1);
history.replaceState(null, "", location.pathname);
const requestForm = document.getElementById("request-link");
const passwordForm = document.getElementById("set-password");
requestForm.hidden = Boolean(recoveryToken);
passwordForm.hidden = !recoveryToken;

const recoveryForm = recoveryToken ? passwordForm : requestForm;
recoveryForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = document.getElementById("message");
  const button = recoveryForm.querySelector("button");
  button.disabled = true;
  const data = Object.fromEntries(new FormData(recoveryForm));
  if (recoveryToken) data.token = recoveryToken;
  try {
    const endpoint = recoveryToken ? "reset-password" : "forgot-password";
    const response = await fetch("/api/v1/auth/" + endpoint, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(data),
    });
    if (!response.ok) {
      const error = await response.json();
      message.textContent = typeof error.detail === "string" ? error.detail : "Check the form and try again.";
      return;
    }
    recoveryForm.hidden = true;
    message.textContent = recoveryToken ? "Password saved. You can sign in now."
      : "If that email belongs to an active account, check your inbox for a password link.";
  } catch {
    message.textContent = "Could not reach the server. Try again.";
  } finally {
    button.disabled = false;
  }
});
