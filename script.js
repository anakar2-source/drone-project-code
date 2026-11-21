const editor = document.querySelector("#code-editor");
const saveStatus = document.querySelector("#save-status");
const copyButton = document.querySelector("#copy-button");
const downloadButton = document.querySelector("#download-button");

const savedCode = localStorage.getItem("drone-project-code");
if (savedCode !== null) {
  editor.value = savedCode;
}

editor.addEventListener("input", () => {
  localStorage.setItem("drone-project-code", editor.value);
  saveStatus.textContent = "Saving...";

  window.clearTimeout(saveStatus.timer);
  saveStatus.timer = window.setTimeout(() => {
    saveStatus.textContent = "Saved in this browser";
  }, 350);
});

editor.addEventListener("keydown", (event) => {
  if (event.key !== "Tab") return;

  event.preventDefault();
  const start = editor.selectionStart;
  const end = editor.selectionEnd;
  editor.setRangeText("    ", start, end, "end");
  editor.dispatchEvent(new Event("input"));
});

copyButton.addEventListener("click", async () => {
  await navigator.clipboard.writeText(editor.value);
  copyButton.textContent = "Copied!";
  window.setTimeout(() => {
    copyButton.textContent = "Copy code";
  }, 1200);
});

downloadButton.addEventListener("click", () => {
  const blob = new Blob([editor.value], { type: "text/x-python;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");

  link.href = url;
  link.download = "main.py";
  link.click();
  URL.revokeObjectURL(url);
});
