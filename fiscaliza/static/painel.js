document.querySelectorAll("[data-marcar-todos]").forEach((todos) => {
  todos.addEventListener("change", () => {
    todos.form.querySelectorAll('input[name="indicio"]').forEach((i) => { i.checked = todos.checked; });
  });
});

document.querySelectorAll("form[data-ocupado]").forEach((formulario) => {
  formulario.addEventListener("submit", () => {
    const botao = formulario.querySelector("button");
    botao.disabled = true;
    botao.textContent = formulario.dataset.ocupado;
  });
});
