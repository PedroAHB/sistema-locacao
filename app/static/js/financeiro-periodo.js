// Financeiro: período personalizado dos filtros das contas.
// (Antes ficava dentro de app/templates/financeiro.html; foi para um arquivo próprio na Fase 6.)
function onPeriodoChange(select, valor) {
  var custom = select.closest('form').querySelector('.periodo-custom');
  if (valor === 'personalizado') {
    custom.style.display = 'flex';
  } else {
    custom.style.display = 'none';
    custom.querySelectorAll('input[type="date"]').forEach(function(i){ i.value = ''; });
    select.form.submit();
  }
}

// o campo "Período" de cada filtro (data-filtro-periodo) chama onPeriodoChange(campo, valor) ao mudar
document.querySelectorAll('[data-filtro-periodo]').forEach(function(campo){
  campo.addEventListener('change', function(){ onPeriodoChange(campo, campo.value); });
});
