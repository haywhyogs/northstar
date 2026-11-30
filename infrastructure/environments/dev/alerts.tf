# Alerts for dev (Day 6). Azure Monitor checks a log query on a schedule and emails the on-call person when it matches.
# Starts here in the environment; it moves into a module once a second team (fx-rates) needs the same alerts.

# Who gets told. One action group per environment; every alert sends to it.
resource "azurerm_monitor_action_group" "oncall" {
  name                = "ag-${local.name}-oncall"
  resource_group_name = azurerm_resource_group.this.name
  short_name          = "ns-dev" # max 12 characters, shown in SMS/email headers
  tags                = local.tags

  email_receiver {
    name                    = "platform-oncall"
    email_address           = var.alert_email # set in terraform.tfvars (gitignored), never in Git
    use_common_alert_schema = true
  }
}

# "The payments worker is down": the latest Container insights snapshot of payments-dev has no Running worker pod.
# Fires whether or not anyone is paying: while the worker is down, any payment stays Pending (the outbox keeps it safe).
resource "azurerm_monitor_scheduled_query_rules_alert_v2" "payments_worker_down" {
  name                = "alert-payments-dev-worker-down"
  display_name        = "payments-dev: worker is down"
  description         = "No Running payments-worker pod in payments-dev. Payments will stay Pending until it's back. Runbook: docs/runbooks."
  resource_group_name = azurerm_resource_group.this.name
  location            = local.location
  scopes              = [module.monitoring.log_analytics_workspace_id]
  severity            = 1 # 0 = critical ... 4 = verbose. Customer payments are delayed, so high.

  evaluation_frequency = "PT5M"  # run the query every 5 minutes
  window_duration      = "PT15M" # enough history to always contain the latest snapshot (Container insights reports every 5)

  criteria {
    # Looks only at the LATEST snapshot. v1 counted "Running" over the whole 10-minute window, so rows from before the
    # worker stopped kept it quiet for ~10 extra minutes (2026-11-30 test: email ~19 minutes after the stop).
    # No data at all (agent broken, namespace empty) also returns running = 0 and fires: we want to know that too.
    # Not "latest": Azure's KQL parser rejects it as a name ("could not be parsed at 'latest'"), most likely a reserved word.
    # Test any change by hand first (az monitor log-analytics query); Terraform doesn't check KQL, only Azure does.
    query                   = <<-KQL
      let pods = KubePodInventory | where Namespace == "payments-dev";
      let lastSnapshot = toscalar(pods | summarize max(TimeGenerated));
      pods
      | where TimeGenerated >= lastSnapshot - 1m
      | summarize running = countif(Name startswith "payments-worker" and PodStatus == "Running")
      | where running == 0
    KQL
    time_aggregation_method = "Count" # count the rows the query returns
    operator                = "GreaterThan"
    threshold               = 0 # any row = the worker is down

    failing_periods {
      minimum_failing_periods_to_trigger_alert = 1
      number_of_evaluation_periods             = 1
    }
  }

  auto_mitigation_enabled = true # the alert resolves itself (and emails "Resolved") when the worker is back

  action {
    action_groups = [azurerm_monitor_action_group.oncall.id]
  }

  tags = local.tags
}
