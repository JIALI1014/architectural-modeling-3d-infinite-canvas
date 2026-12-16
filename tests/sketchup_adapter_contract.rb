# SDK-double contract test. It never loads SketchUp or opens a native document.
require 'json'
require 'base64'
require 'zlib'
require 'tempfile'

module UI
  class Menu
    def add_submenu(name); self; end
    def add_item(name, &action); end
  end
  def self.menu(name); Menu.new; end
  def self.messagebox(message); @message = message; end
  class HtmlDialog
    STYLE_DIALOG = 1
    attr_reader :url
    def initialize(**options); @visible = false; end
    def set_on_closed(&action); @closed = action; end
    def set_url(value); @url = value; end
    def visible?; @visible; end
    def show; @visible = true; end
    def bring_to_front; end
  end
end

module Sketchup
  class << self
    attr_accessor :active_model
  end
end

load File.expand_path('../adapters/sketchup/architectural_canvas.rb', __dir__)
adapter = ArchitecturalModelingCanvas
settings = {'schema_version' => adapter::SCHEMA, 'application' => 'sketchup',
  'origin' => 'http://127.0.0.1:12345', 'session_id' => 'a' * 32, 'token' => 'b' * 64}
checks = []

def check(value, label)
  raise label unless value
end

check(adapter.validate_connector(settings).frozen?, 'connector snapshot is mutable')
['https://127.0.0.1:12345', 'http://localhost:12345', 'http://127.0.0.1:12345/',
 'http://127.0.0.1:12345?token=fake', 'http://user@127.0.0.1:12345',
 'http://127.0.0.1:12345.evil.example', 'http://127.0.0.1:65536'].each do |origin|
  begin
    adapter.validate_connector(settings.merge('origin' => origin))
    raise 'unsafe origin accepted'
  rescue adapter::AdapterError
  end
end
checks << 'connector_validation'

Tempfile.create(['canvas-connector-test', '.json']) do |file|
  file.write(JSON.generate(settings)); file.flush
  check(adapter.configure(file.path), 'explicit local configuration failed')
end
checks << 'local_configuration'

class FakeResponse
  attr_reader :code
  def initialize(value, code = '200'); @value, @code = value, code; end
  def read_body; yield JSON.generate(@value); end
end

class FakeHttp
  attr_accessor :open_timeout, :read_timeout, :write_timeout, :max_retries, :fail_once, :code
  attr_reader :requests
  def initialize(session)
    @session, @requests, @code = session, [], '200'
  end
  def request(message)
    @requests << message
    if @fail_once
      @fail_once = false
      raise IOError, 'simulated network interruption'
    end
    result = message.method == 'GET' ? {'ok' => true, 'session_id' => @session} : {'ok' => true, 'image_id' => 'c' * 32}
    yield FakeResponse.new(result, @code)
  end
end

http = FakeHttp.new(settings['session_id'])
arguments = []
Net::HTTP.singleton_class.alias_method :canvas_test_original_new, :new
Net::HTTP.define_singleton_method(:new) { |*args| arguments << args; http }
begin
  adapter.open_canvas
  check(adapter.instance_variable_get(:@dialog).url == settings['origin'] + '/#token=' + settings['token'], 'native window URL differs')
  check(arguments.last == ['127.0.0.1', 12345, nil], 'proxy or remote connection used')
  check(http.max_retries == 0, 'automatic HTTP retry was not disabled')
  checks << 'authenticated_native_window'

  view_class = Class.new do
    attr_reader :vpwidth, :vpheight, :written_path
    attr_accessor :switch_during_capture, :selection_during_capture
    def initialize; @vpwidth, @vpheight = 120, 80; end
    def write_image(filename:, width:, height:, **options)
      @written_path = filename
      chunk = lambda do |kind, value|
        [value.bytesize].pack('N') + kind + value + [Zlib.crc32(kind + value)].pack('N')
      end
      header = [width, height, 8, 6, 0, 0, 0].pack('NNC5')
      pixels = ("\0" + "\0\0\0\xff".b * width) * height
      File.binwrite(filename, "\x89PNG\r\n\x1a\n".b + chunk.call('IHDR', header) + chunk.call('IDAT', Zlib.deflate(pixels)) + chunk.call('IEND', ''.b))
      Sketchup.active_model = Struct.new(:title).new('Other document') if @switch_during_capture
      Sketchup.active_model.selection = @selection_during_capture if @selection_during_capture
      true
    end
  end
  view = view_class.new
  entity = Struct.new(:persistent_id)
  model = Struct.new(:title, :active_view, :active_path, :selection).new(
    'Independent technical document', view, [entity.new(11), entity.new(22)], [entity.new(44), entity.new(33)])
  Sketchup.active_model = model
  result = adapter.capture_current
  check(result['ok'], 'capture did not return real service receipt')
  post = http.requests.select { |message| message.method == 'POST' }
  check(post.length == 1, 'unexpected capture upload count')
  payload = JSON.parse(post.last.body)
  check(payload['document'] == payload['document_after'], 'capture document observation differs')
  check(payload['document']['selection'] == ['11/22/33', '11/22/44'], 'nested selection paths are missing or unordered')
  check(payload['application'] == 'sketchup' && payload['session_id'] == settings['session_id'], 'wrong app/session')
  check(!payload['document'].key?('path'), 'native model disk path was sent')
  check(Base64.strict_decode64(payload['data_url'].split(',', 2).last).start_with?("\x89PNG\r\n\x1a\n".b), 'not a native PNG payload')
  check(!File.exist?(view.written_path), 'owned temporary screenshot was retained')
  checks << 'native_capture_payload_and_cleanup'

  previous = post.length
  view.selection_during_capture = [entity.new(55)]
  begin
    adapter.capture_current
    raise 'selection switch was accepted'
  rescue adapter::AdapterError => error
    check(error.message.include?('selection'), 'wrong selection failure')
  end
  check(http.requests.count { |message| message.method == 'POST' } == previous, 'switched selection was uploaded')
  check(!File.exist?(view.written_path), 'selection change left the owned temp file')
  view.selection_during_capture = nil
  view.switch_during_capture = true
  begin
    adapter.capture_current
    raise 'document switch was accepted'
  rescue adapter::AdapterError => error
    check(error.message.include?('document changed'), 'wrong capture failure')
  end
  check(http.requests.count { |message| message.method == 'POST' } == previous, 'switched document was uploaded')
  check(!File.exist?(view.written_path), 'failed capture left the owned temp file')
  checks << 'document_switch_rejected_before_upload'

  Sketchup.active_model = model
  view.switch_during_capture = false
  http.fail_once = true
  count = http.requests.length
  begin
    adapter.request(settings, 'POST', '/api/native-capture', {'fixture' => true})
    raise 'failed request was treated as success'
  rescue adapter::AdapterError => error
    check(!error.message.include?(settings['token']), 'failure disclosed the credential')
  end
  check(http.requests.length == count + 1, 'request was automatically replayed')
  checks << 'uncertain_request_not_replayed'

  http.code = '307'
  count = http.requests.length
  begin
    adapter.request(settings, 'POST', '/api/native-capture', {'fixture' => true})
    raise 'redirect was accepted'
  rescue adapter::AdapterError
  end
  check(http.requests.length == count + 1, 'redirect was followed')
  checks << 'redirect_rejected'
ensure
  Net::HTTP.singleton_class.alias_method :new, :canvas_test_original_new
  Net::HTTP.singleton_class.remove_method :canvas_test_original_new
end

puts JSON.generate({'ok' => true, 'checks' => checks, 'live_sketchup_tested' => false})
