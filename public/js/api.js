// Small fetch wrapper: every failure becomes an Error with a message fit for the screen.
export async function api(path, body, { timeout = 15000 } = {}) {
  const options = { signal: AbortSignal.timeout(timeout) };
  if (body !== undefined) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    throw new Error(error.name === "TimeoutError" ? "The server took too long to answer." : "Cannot reach the server. Check your internet connection.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.message || `Something went wrong on the server (error ${response.status}).`);
  return data;
}
