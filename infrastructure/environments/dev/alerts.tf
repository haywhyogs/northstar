# Payments alerts for dev. Candidates for a module once other workloads need the same set.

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
  description         = "No Running payments-worker pod in payments-dev. Payments will stay Pending until it's back. Runbook: docs/runbooks/worker-down.md."
  resource_group_name = azurerm_resource_group.this.name
  location            = local.location
  scopes              = [module.monitoring.log_analytics_workspace_id]
  severity            = 1 # 0 = critical ... 4 = verbose. Customer payments are delayed, so high.

  evaluation_frequency = "PT5M"  # run the query every 5 minutes
  window_duration      = "PT15M" # enough history to always contain the latest snapshot (Container insights reports every 5)

  criteria {
    # Latest snapshot only, so older Running rows can't delay the alert (see the 2026-11-30 incident report).
    # No data at all also fires. Terraform does not validate KQL: test changes with `az monitor log-analytics query`.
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

# "Messages are in the dead-letter queue": a payment message failed too often (or expired) and was parked.
# Each one is a payment stuck in Pending until someone fixes the cause and redrives it (docs/runbooks/dead-letter-redrive.md).
# A metric alert (not a log query): Service Bus publishes this count every minute, so it's faster and needs no KQL.
resource "azurerm_monitor_metric_alert" "payments_dead_letters" {
  name                = "alert-payments-dev-dead-letters"
  description         = "Dead-lettered messages on the payments queue in dev. Payments are stuck in Pending. Runbook: docs/runbooks/dead-letter-redrive.md."
  resource_group_name = azurerm_resource_group.this.name
  scopes              = [module.messaging.id]
  severity            = 2 # payments stuck, but no data lost: the messages are kept for investigation
  frequency           = "PT1M"
  window_size         = "PT5M"
  auto_mitigate       = true # resolves when the queue is empty again (after a redrive)

  criteria {
    metric_namespace = "Microsoft.ServiceBus/namespaces"
    metric_name      = "DeadletteredMessages"
    aggregation      = "Maximum"
    operator         = "GreaterThan"
    threshold        = 0

    dimension {
      name     = "EntityName" # the queue
      operator = "Include"
      values   = ["payments"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.oncall.id
  }

  tags = local.tags
}

# "A payment has been Pending too long": the customer-impact alert. It catches stuck payments whatever the cause (worker down,
# database or Service Bus problem, a bug), unlike the worker-down alert, which watches one component.
# Matches "payment accepted" log lines with no "payment completed" line for the same payment_id after 10 minutes
# (allowing for log ingestion delay). Limited to a one-hour window; production would use a pending-payments metric.
resource "azurerm_monitor_scheduled_query_rules_alert_v2" "payments_pending_too_long" {
  name                = "alert-payments-dev-pending-too-long"
  display_name        = "payments-dev: payment pending over 10 minutes"
  description         = "A payment was accepted 10+ minutes ago and hasn't completed. Customers are affected. Runbooks: docs/runbooks/worker-down.md, docs/runbooks/dead-letter-redrive.md."
  resource_group_name = azurerm_resource_group.this.name
  location            = local.location
  scopes              = [module.monitoring.log_analytics_workspace_id]
  severity            = 1 # customers' money is in flight

  evaluation_frequency = "PT5M"
  window_duration      = "PT1H"

  criteria {
    query                   = <<-KQL
      let logs = ContainerLogV2 | where PodNamespace == "payments-dev";
      let accepted = logs
          | where ContainerName == "api" and tostring(LogMessage.message) == "payment accepted"
          | project acceptedAt = TimeGenerated, paymentId = tostring(LogMessage.payment_id);
      let completed = logs
          | where ContainerName == "worker" and tostring(LogMessage.message) in ("payment completed", "payment already completed")
          | project paymentId = tostring(LogMessage.payment_id);
      accepted
      | where acceptedAt < ago(10m)
      | join kind=leftanti completed on paymentId
    KQL
    time_aggregation_method = "Count" # each row = one stuck payment
    operator                = "GreaterThan"
    threshold               = 0

    failing_periods {
      minimum_failing_periods_to_trigger_alert = 1
      number_of_evaluation_periods             = 1
    }
  }

  auto_mitigation_enabled = true

  action {
    action_groups = [azurerm_monitor_action_group.oncall.id]
  }

  tags = local.tags
}
