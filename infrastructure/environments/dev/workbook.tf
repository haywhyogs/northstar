# Ops dashboard for payments-dev: an Azure Monitor Workbook (free) on the same Log Analytics data the alerts use.
# Alerts say WHEN to look, this dashboard shows WHERE (trends and spikes), the logs explain WHY.
# Portal: Monitor → Workbooks → "payments-dev operations" (or the resource group → the workbook).
# If a tile shows a query error, fix its KQL here; a bad query never breaks the apply, it only breaks that tile.

locals {
  workspace_id_lower = lower(module.monitoring.log_analytics_workspace_id) # workbooks expect lower-case resource IDs

  # Each tile: a title, a KQL query, how to draw it, and its width (100 = full row, 50 = half).
  ops_tiles = [
    {
      title = "Services right now (latest snapshot)"
      chart = "table"
      width = "50"
      query = <<-KQL
        let pods = KubePodInventory | where Namespace == "payments-dev";
        let lastSnapshot = toscalar(pods | summarize max(TimeGenerated));
        pods
        | where TimeGenerated >= lastSnapshot - 1m and Name !startswith "payments-migrate"
        | extend Service = extract(@"^payments-([a-z]+)", 1, Name)
        | summarize Running = dcountif(Name, PodStatus == "Running"), Pods = dcount(Name), Restarts = max(PodRestartCount) by Service
        | order by Service asc
      KQL
    },
    {
      title = "Payments stuck: accepted, not completed (oldest first)"
      chart = "table"
      width = "50"
      query = <<-KQL
        let logs = ContainerLogV2 | where PodNamespace == "payments-dev";
        let accepted = logs
            | where ContainerName == "api" and tostring(LogMessage.message) == "payment accepted"
            | project AcceptedAt = TimeGenerated, PaymentId = tostring(LogMessage.payment_id), AmountCents = toint(LogMessage.amount_cents);
        let completed = logs
            | where ContainerName == "worker" and tostring(LogMessage.message) in ("payment completed", "payment already completed")
            | project PaymentId = tostring(LogMessage.payment_id);
        accepted
        | join kind=leftanti completed on PaymentId
        | extend MinutesPending = datetime_diff("minute", now(), AcceptedAt)
        | order by AcceptedAt asc
      KQL
    },
    {
      title = "Running pods per service (a drop = something went down)"
      chart = "timechart"
      width = "100"
      query = <<-KQL
        KubePodInventory
        | where Namespace == "payments-dev" and PodStatus == "Running" and Name !startswith "payments-migrate"
        | extend Service = extract(@"^payments-([a-z]+)", 1, Name)
        | summarize Pods = dcount(Name) by Service, bin(TimeGenerated, 5m)
      KQL
    },
    {
      title = "Payments accepted vs completed (gap = backlog)"
      chart = "timechart"
      width = "50"
      query = <<-KQL
        ContainerLogV2
        | where PodNamespace == "payments-dev"
        | extend Event = tostring(LogMessage.message)
        | where Event in ("payment accepted", "payment completed")
        | summarize Payments = count() by Event, bin(TimeGenerated, 5m)
      KQL
    },
    {
      title = "API requests by status code (health checks excluded)"
      chart = "timechart"
      width = "50"
      query = <<-KQL
        ContainerLogV2
        | where PodNamespace == "payments-dev" and ContainerName == "api"
        | where tostring(LogMessage.message) == "request" and tostring(LogMessage.path) !startswith "/health"
        | extend StatusCode = tostring(LogMessage.status_code)
        | summarize Requests = count() by StatusCode, bin(TimeGenerated, 5m)
      KQL
    },
    {
      title = "Warnings and errors (newest first)"
      chart = "table"
      width = "100"
      query = <<-KQL
        ContainerLogV2
        | where PodNamespace == "payments-dev"
        | extend Level = tostring(LogMessage.level)
        | where Level in ("WARNING", "ERROR", "CRITICAL")
        | project TimeGenerated, Service = ContainerName, Level, Message = tostring(LogMessage.message), CorrelationId = tostring(LogMessage.correlation_id)
        | order by TimeGenerated desc
        | take 50
      KQL
    },
  ]
}

# Workbooks need a GUID as their resource name; random_uuid keeps it stable in state.
resource "random_uuid" "ops_workbook" {}

resource "azurerm_application_insights_workbook" "ops" {
  name                = random_uuid.ops_workbook.result
  resource_group_name = azurerm_resource_group.this.name
  location            = local.location
  display_name        = "payments-dev operations"
  # "azure monitor" = listed in Monitor → Workbooks. (Set to the workspace ID, it only showed under the workspace's own
  # Workbooks page, which is hard to find.) The queries still read the workspace, via fallbackResourceIds below.
  source_id = "azure monitor"
  category  = "workbook"
  tags      = local.tags

  data_json = jsonencode({
    version = "Notebook/1.0"
    items = concat(
      [
        {
          type = 1
          name = "intro"
          content = {
            json = join("\n", [
              "## payments-dev operations",
              "Last 24 hours. Container insights sends data every ~5 minutes, so the newest point can lag a few minutes.",
              "Node and pod CPU/memory: AKS cluster → Monitoring → **Insights**. Fired alerts: **Monitor → Alerts**.",
              "Runbooks: `docs/runbooks/worker-down.md`, `docs/runbooks/dead-letter-redrive.md`.",
            ])
          }
        }
      ],
      [
        for i, tile in local.ops_tiles : {
          type        = 3
          name        = "tile-${i}"
          customWidth = tile.width
          content = {
            version      = "KqlItem/1.0"
            title        = tile.title
            query        = tile.query
            queryType    = 0 # Log Analytics
            resourceType = "microsoft.operationalinsights/workspaces"
            # Which workspace each tile queries. Needed for a workbook listed under "azure monitor": without it every tile
            # says "No Log Analytics workspace resources are selected" (fallbackResourceIds alone isn't enough).
            crossComponentResources = [local.workspace_id_lower]
            visualization           = tile.chart
            size                    = 0
            timeContext             = { durationMs = 86400000 } # 24 hours
          }
        }
      ]
    )
    fallbackResourceIds = [local.workspace_id_lower]
    "$schema"           = "https://github.com/Microsoft/Application-Insights-Workbooks/blob/master/schema/workbook.json"
  })
}
