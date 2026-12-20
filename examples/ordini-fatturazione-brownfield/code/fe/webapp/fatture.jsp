<%-- Rif. ultima modifica: OF-2050 --%>
<%@ page contentType="text/html; charset=ISO-8859-1" %>
<%@ page import="java.util.*, java.text.SimpleDateFormat" %>
<%@ page import="it.demo.of.ordini.Order, it.demo.of.fatturazione.*, it.demo.of.common.BusinessException" %>
<%!
    private static String h(String s) {
        if (s == null) {
            return "";
        }
        return s.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll("\"", "&quot;");
    }

    private static String data(java.util.Date d) {
        if (d == null) {
            return "-";
        }
        return new SimpleDateFormat("dd/MM/yyyy").format(d);
    }

    private static long numero(String testo) {
        try {
            return Long.parseLong(testo.trim());
        } catch (Exception e) {
            return 0;
        }
    }
%>
<%
    String utente = (String) session.getAttribute("utente");
    if (utente == null) {
        response.sendError(HttpServletResponse.SC_UNAUTHORIZED);
        return;
    }
    request.setCharacterEncoding("ISO-8859-1");

    InvoiceService invoiceService = new InvoiceService();
    String messaggio = null;
    String errore = null;
    long idFatturaDaMostrare = numero(request.getParameter("id"));

    // --- operazioni (POST) -----------------------------------------------------------------------
    String azione = request.getParameter("azione");
    if ("POST".equals(request.getMethod()) && azione != null) {
        try {
            if ("emetti".equals(azione)) {
                Invoice emessa = invoiceService.emettiFattura(numero(request.getParameter("idOrdine")), new Date(), utente);
                idFatturaDaMostrare = emessa.getIdFattura();
                messaggio = "Fattura " + emessa.getNumFattura() + " emessa.";
            } else if ("emettiTutte".equals(azione)) {
                List<Invoice> emesse = invoiceService.emettiTutte(new Date(), utente);
                messaggio = "Fatture emesse: " + emesse.size() + ". Gli ordini non fatturabili restano in elenco.";
            } else if ("paga".equals(azione)) {
                invoiceService.registraPagamento(numero(request.getParameter("idFattura")));
                idFatturaDaMostrare = numero(request.getParameter("idFattura"));
                messaggio = "Pagamento registrato.";
            }
        } catch (BusinessException e) {
            errore = e.getCodice() + ": " + e.getMessage();
        }
    }

    // --- fattura da mostrare, se richiesta -------------------------------------------------------
    Invoice fattura = null;
    if (idFatturaDaMostrare > 0) {
        try {
            fattura = invoiceService.findById(idFatturaDaMostrare);
        } catch (BusinessException e) {
            errore = e.getCodice() + ": " + e.getMessage();
        }
    }

    // --- ordini evasi in attesa di fattura (maschera "Fatture da emettere") ----------------------
    List<Order> daFatturare = invoiceService.ordiniDaFatturare();
    long idOrdineSelezionato = numero(request.getParameter("idOrdine"));
%>
<html>
<head>
<title>Fatture</title>
<script type="text/javascript" src="js/comune.js"></script>
<style type="text/css">
  body { font-family: Verdana, Arial, sans-serif; font-size: 12px; margin: 16px; }
  table.elenco { border-collapse: collapse; }
  table.elenco th { background-color: #003366; color: #ffffff; padding: 3px 8px; text-align: left; }
  table.elenco td { border-bottom: 1px solid #cccccc; padding: 3px 8px; }
  tr.scelto td { background-color: #fff6cc; }
  .ok { color: #006600; font-weight: bold; }
  .ko { color: #aa0000; font-weight: bold; }
</style>
</head>
<body>
<p><a href="menu.jsp">Menu</a> &raquo; Fatture</p>
<h2>Fatture</h2>
<% if (messaggio != null) { %><p class="ok"><%= h(messaggio) %></p><% } %>
<% if (errore != null) { %><p class="ko"><%= h(errore) %></p><% } %>

<h3>Ordini evasi da fatturare</h3>
<table class="elenco" cellpadding="0" cellspacing="0">
<tr><th>Ordine</th><th>Cliente</th><th>Evaso il</th><th align="right">Totale</th><th></th></tr>
<% for (Order o : daFatturare) { %>
<tr<%= o.getIdOrdine() == idOrdineSelezionato ? " class=\"scelto\"" : "" %>>
  <td><a href="ordine-dettaglio.jsp?id=<%= o.getIdOrdine() %>"><%= h(o.getNumOrdine()) %></a></td>
  <td><%= h(o.getCompanyName()) %></td>
  <td><%= data(o.getDtEvasione()) %></td>
  <td align="right"><%= o.getTotOrdine() %></td>
  <td>
    <form method="post" action="fatture.jsp" style="margin: 0"
          onsubmit="return confermaAzione('Emettere la fattura per l\'ordine <%= h(o.getNumOrdine()) %>?')">
      <input type="hidden" name="azione" value="emetti">
      <input type="hidden" name="idOrdine" value="<%= o.getIdOrdine() %>">
      <input type="submit" value="Emetti fattura">
    </form>
  </td>
</tr>
<% } %>
<% if (daFatturare.isEmpty()) { %>
<tr><td colspan="5"><i>Nessun ordine in attesa di fattura.</i></td></tr>
<% } %>
</table>
<% if (!daFatturare.isEmpty()) { %>
<form method="post" action="fatture.jsp" onsubmit="return confermaAzione('Emettere tutte le fatture in elenco?')">
<input type="hidden" name="azione" value="emettiTutte">
<p><input type="submit" value="Emetti tutte"></p>
</form>
<% } %>

<% if (fattura != null) { %>
<h3>Fattura <%= h(fattura.getNumFattura()) %></h3>
<table cellpadding="2" cellspacing="0">
<tr><td>Emessa il</td><td><%= data(fattura.getIssueDate()) %></td></tr>
<tr><td>Cliente</td><td><%= fattura.getIdCliente() %></td></tr>
<tr><td>Ordine</td><td><a href="ordine-dettaglio.jsp?id=<%= fattura.getIdOrdine() %>"><%= fattura.getIdOrdine() %></a></td></tr>
<tr><td>Imponibile</td><td><%= fattura.getImponibile() %></td></tr>
<tr><td>Sconto</td><td><%= fattura.getImportoSconto() %></td></tr>
<tr><td>IVA</td><td><%= fattura.getImportoIva() %></td></tr>
<tr><td>Totale</td><td><b><%= fattura.getTotale() %></b></td></tr>
<tr><td>Scadenza</td><td><%= data(fattura.getDtScadenza()) %></td></tr>
<tr><td>Pagamento</td><td><%= fattura.isAperta() ? "APERTA" : "PAGATA" %></td></tr>
<tr><td>Esportata</td><td><%= "S".equals(fattura.getFlgEsportata()) ? "si" : "no" %></td></tr>
</table>
<% if (fattura.isAperta()) { %>
<form method="post" action="fatture.jsp" onsubmit="return confermaAzione('Registrare il pagamento?')">
<input type="hidden" name="azione" value="paga">
<input type="hidden" name="idFattura" value="<%= fattura.getIdFattura() %>">
<p><input type="submit" value="Registra pagamento"></p>
</form>
<% } %>
<% } %>

<h3>Cerca una fattura</h3>
<form method="get" action="fatture.jsp">
Numero interno <input type="text" name="id" size="8"> <input type="submit" value="Mostra">
</form>
</body>
</html>
