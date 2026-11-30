// Registrar pagamento: data e hora de agora, se vier vazia.
// (Antes ficava dentro de app/templates/financeiro_pagamento.html; foi para um arquivo próprio na Fase 6.)
const campoData = document.getElementById('input-data-hora');
if (!campoData.value) {
  const agora = new Date();
  const pad = n => String(n).padStart(2, '0');
  campoData.value = `${agora.getFullYear()}-${pad(agora.getMonth()+1)}-${pad(agora.getDate())}T${pad(agora.getHours())}:${pad(agora.getMinutes())}`;
}
