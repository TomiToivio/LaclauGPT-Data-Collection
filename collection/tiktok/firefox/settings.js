const token = document.getElementById("token");
const enabled = document.getElementById("enabled");
browser.storage.local.get(["token","enabled"]).then(data => {
  token.value = data.token || ""; enabled.checked = !!data.enabled;
});
document.getElementById("save").onclick = async () => {
  await browser.storage.local.set({token:token.value,enabled:enabled.checked});
  document.getElementById("status").textContent = "Saved";
};
