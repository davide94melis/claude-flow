<%-- Rif. ultima modifica: OF-2049 --%>
<%@ page contentType="text/html; charset=ISO-8859-1" %>
<%@ page import="java.util.*, java.text.SimpleDateFormat" %>
<%@ page import="it.demo.of.ordini.*, it.demo.of.common.BusinessException" %>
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
%>
<%
    String utente = (String) session.getAttribute("utente");
    if (utente == null) {
        response.sendError(HttpServletResponse.SC_UNAUTHORIZED);
        return;
    }
    request.setCharacterEncoding("ISO-8859-1");

    long idOrdine = 0;
    try {
        idOrdine = Long.parseLong(request.getParameter("id"));
    } catch (Exception e) {
        response.sendRedirect("ordini.jsp");
        return;
    }

    OrderService orderService = new OrderService();
    String messaggio = null;
    String errore = null;

    // --- avanzamento di stato (POST dai pulsanti della scheda) -----------------------------------
    String azione = request.getParameter("azione");
    if ("POST".equals(request.getMethod()) && azione != null) {
        try {
            if ("conferma".equals(azione)) {
                orderService.conferma(idOrdine);
                messaggio = "Ordine confermato.";
            } else if ("evadi".equals(azione)) {
                orderService.evadi(idOrdine);
                messaggio = "Ordine evaso: ora si puo' fatturare.";
            } else if ("annulla".equals(azione)) {
                orderService.annulla(idOrdine);
                messaggio = "Ordine annullato.";
            }
        } catch (BusinessException e) {
            errore = e.getCodice() + ": " + e.getMessage();
        }
    }

    Order ordine = orderService.findById(idOrdine);
    OrderStatus stato = ordine.getStato();
%>
<html>
<head>
<title>Ordine <%= h(ordine.getNumOrdine()) %></title>
<script type="text/javascript" src="js/comune.js"></script>
<script type="text/javascript" src="js/ordine.js"></script>
<style type="text/css">
  body { font-family: Verdana, Arial, sans-serif; font-size: 12px; margin: 16px; }
  table.testata td { padding: 2px 12px 2px 0; }
  table.righe { border-collapse: collapse; margin-top: 12px; }
  table.righe th { background-color: #003366; color: #ffffff; padding: 3px 8px; text-align: left; }
  table.righe td { border-bottom: 1px solid #cccccc; padding: 3px 8px; }
  .ok { color: #006600; font-weight: bold; }
  .ko { color: #aa0000; font-weight: bold; }
</style>
</head>
<body>
<p><a href="menu.jsp">Menu</a> &raquo; <a href="ordini.jsp">Ordini</a> &raquo; <%= h(ordine.getNumOrdine()) %></p>
<h2>Ordine <%= h(ordine.getNumOrdine()) %></h2>
<% if (messaggio != null) { %><p class="ok"><%= h(messaggio) %></p><% } %>
<% if (errore != null) { %><p class="ko"><%= h(errore) %></p><% } %>

<table class="testata" cellpadding="0" cellspacing="0">
<tr><td>Cliente</td><td><b><%= h(ordine.getCompanyName()) %></b> (<%= ordine.getCodCli() %>)</td></tr>
<tr><td>Stato</td><td><b><%= stato.getCodice() %></b> - <%= stato.name() %></td></tr>
<tr><td>Data ordine</td><td><%= data(ordine.getDtOrdine()) %></td></tr>
<tr><td>Confermato il</td><td><%= data(ordine.getDtConferma()) %></td></tr>
<tr><td>Evaso il</td><td><%= data(ordine.getDtEvasione()) %></td></tr>
<tr><td>Totale</td><td><b><%= ordine.getTotOrdine() %></b></td></tr>
<tr><td>Inserito da</td><td><%= h(ordine.getUtenteIns()) %></td></tr>
<tr><td>Note</td><td><%= h(ordine.getNote()) %></td></tr>
</table>

<table class="righe" cellpadding="0" cellspacing="0">
<tr><th>Riga</th><th>Articolo</th><th align="right">Quantita'</th><th align="right">Prezzo</th><th align="right">Importo</th></tr>
<% for (OrderLine riga : ordine.getRighe()) { %>
<tr>
  <td><%= riga.getNumRiga() %></td>
  <td><%= riga.getIdArt() %></td>
  <td align="right"><%= riga.getQta() %></td>
  <td align="right"><%= riga.getPrezzoUnit() %></td>
  <td align="right"><%= riga.getImporto() %></td>
</tr>
<% } %>
</table>

<form name="avanzamento" method="post" action="ordine-dettaglio.jsp?id=<%= ordine.getIdOrdine() %>">
<input type="hidden" name="azione" value="">
<p>
<% if (stato.canMoveTo(OrderStatus.CONFERMATO)) { %>
  <input type="submit" value="Conferma" onclick="return avanzaOrdine(this.form, 'conferma', 'Confermare l\'ordine?')">
<% } %>
<% if (stato.canMoveTo(OrderStatus.EVASO)) { %>
  <input type="submit" value="Evadi" onclick="return avanzaOrdine(this.form, 'evadi', 'Segnare l\'ordine come evaso?')">
<% } %>
<% if (stato.canMoveTo(OrderStatus.ANNULLATO)) { %>
  <input type="submit" value="Annulla ordine" onclick="return avanzaOrdine(this.form, 'annulla', 'Annullare l\'ordine?')">
<% } %>
</p>
</form>

<% if (stato == OrderStatus.EVASO || stato == OrderStatus.FATTURATO) { %>
<p><a href="fatture.jsp?idOrdine=<%= ordine.getIdOrdine() %>">Vai alla fatturazione di questo ordine</a></p>
<% } %>
</body>
</html>
