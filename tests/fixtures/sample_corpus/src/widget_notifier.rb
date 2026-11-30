# Sample Ruby service fixture, mirroring the structure of a real file in
# this project's ingested corpus (src/email/email_server.rb from the
# OpenTelemetry Demo) — used to exercise HeuristicCodeChunker without
# depending on network access.

require "json"

class WidgetNotifier
  def initialize(endpoint)
    @endpoint = endpoint
  end

  def notify(widget_id, event)
    payload = { widget_id: widget_id, event: event }
    send_request(payload)
  end

  private

  def send_request(payload)
    puts "POST #{@endpoint} #{payload.to_json}"
  end
end

def standalone_helper(x)
  if x > 0
    x * 2
  else
    0
  end
end
