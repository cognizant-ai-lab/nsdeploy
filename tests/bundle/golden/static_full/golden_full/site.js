// Golden-output fixture: a site customization hook.
export async function customize({ root }) {
  root.dataset.golden = "true";
}
