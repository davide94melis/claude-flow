<%-- Rif. ultima modifica: OF-2052 --%>
<%@ page contentType="text/html; charset=ISO-8859-1" %>
<%@ page import="java.util.Date, java.text.SimpleDateFormat" %>
<%--
    menu.jsp - pagina iniziale dopo l'accesso. L'utente e il ruolo li mette in sessione il filtro
    di autenticazione (attributi "utente" e "ruolo"); senza utente non si entra.
--%>
<%
    String utente = (String) session.getAttribute("utente");
    String ruolo = (String) session.getAttribute("ruolo");
    if (utente == null) {
        response.sendError(HttpServletResponse.SC_UNAUTHORIZED);
        return;
    }
    String oggi = new SimpleDateFormat("dd/MM/yyyy").format(new Date());
%>
<html>
<head>
<title>Ordini e fatturazione - Menu</title>
<style type="text/css">
  body { font-family: Verdana, Arial, sans-serif; font-size: 12px; margin: 0; }
  #testata { background-color: #003366; color: #ffffff; padding: 8px 16px; }
  #testata span { float: right; }
  #corpo { padding: 16px; }
  ul.menu { list-style-type: square; line-height: 24px; }
  ul.menu a { font-weight: bold; }
  td.nota { color: #666666; padding-left: 12px; }
</style>
</head>
<body>
<div id="testata">
  <span>Utente: <b><%= utente %></b> (<%= ruolo == null ? "UTENTE" : ruolo %>) - <%= oggi %></span>
  Ordini e fatturazione
</div>
<div id="corpo">
<h2>Menu principale</h2>
<table cellpadding="0" cellspacing="0" border="0">
<tr>
  <td>
    <ul class="menu">
      <li><a href="ordini.jsp">Ordini</a></li>
    </ul>
  </td>
  <td class="nota">elenco, ricerca e inserimento degli ordini dei clienti</td>
</tr>
<tr>
  <td>
    <ul class="menu">
      <li><a href="fatture.jsp">Fatture</a></li>
    </ul>
  </td>
  <td class="nota">fatturazione degli ordini evasi, consultazione e pagamenti</td>
</tr>
<% if ("ADMIN".equals(ruolo)) { %>
<tr>
  <td>
    <ul class="menu">
      <li><a href="clienti-admin.jsp">Anagrafica clienti</a></li>
    </ul>
  </td>
  <td class="nota">solo amministratori: elenco e modifica dei clienti</td>
</tr>
<% } %>
</table>
<hr>
<p>
Per problemi con l'applicazione scrivere al CED (interno 4417). L'esportazione notturna delle
fatture verso lo studio contabile parte da sola dal lunedi al venerdi: non va lanciata a mano.
</p>
</div>
</body>
</html>
