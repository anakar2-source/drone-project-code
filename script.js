const textarea = document.querySelector("#code-editor");
const saveStatus = document.querySelector("#save-status");
const copyButton = document.querySelector("#copy-button");
const downloadButton = document.querySelector("#download-button");
const draftKey = "drone-project-code";
const demoCode = 'print("Hello, drone!")';
const hasCodeMirror = typeof window.CodeMirror === "function";

const editor = hasCodeMirror
  ? window.CodeMirror.fromTextArea(textarea, {
      lineNumbers: true,
      mode: "python",
      theme: "material-darker",
      indentUnit: 4,
      tabSize: 4,
      lineWrapping: false,
      extraKeys: {
        Tab: "insertSoftTab",
        "Shift-Tab": "indentLess",
      },
    })
  : null;

const getCode = () => (editor ? editor.getValue() : textarea.value);
const setCode = (code) => {
  if (editor) {
    editor.setValue(code);
  } else {
    textarea.value = code;
  }
};

let savedCode = localStorage.getItem(draftKey);
if (savedCode === demoCode) {
  localStorage.removeItem(draftKey);
  savedCode = null;
}

if (savedCode !== null) {
  setCode(savedCode);
  saveStatus.textContent = "Restored your browser draft";
}

let hasDraft = savedCode !== null;
let saveTimer;
const saveDraft = () => {
  hasDraft = true;
  localStorage.setItem(draftKey, getCode());
  saveStatus.textContent = "Saving...";

  window.clearTimeout(saveTimer);
  saveTimer = window.setTimeout(() => {
    saveStatus.textContent = "Draft saved in this browser";
  }, 350);
};

if (editor) {
  editor.on("change", saveDraft);
} else {
  textarea.addEventListener("input", saveDraft);
  textarea.addEventListener("keydown", (event) => {
    if (event.key !== "Tab") return;

    event.preventDefault();
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    textarea.setRangeText("    ", start, end, "end");
    textarea.dispatchEvent(new Event("input"));
  });
}

fetch("./main.py")
  .then((response) => {
    if (!response.ok) {
      throw new Error(`Could not load main.py (${response.status})`);
    }
    return response.text();
  })
  .then((source) => {
    if (!hasDraft) {
      setCode(source);
      saveStatus.textContent = hasCodeMirror
        ? "Loaded from main.py"
        : "Loaded from main.py; syntax highlighting unavailable";
    }
  })
  .catch((error) => {
    saveStatus.textContent = "Could not load main.py";
    console.error(error);
  });

copyButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(getCode());
    copyButton.textContent = "Copied!";
    window.setTimeout(() => {
      copyButton.textContent = "Copy code";
    }, 1200);
  } catch (error) {
    saveStatus.textContent = "Could not copy code";
    console.error(error);
  }
});

downloadButton.addEventListener("click", () => {
  const blob = new Blob([getCode()], { type: "text/x-python;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");

  link.href = url;
  link.download = "main.py";
  link.click();
  URL.revokeObjectURL(url);
});
