# Read data nodes only. Ignore YAML object tags, refuse duplicate keys and aliases.
require 'psych'
require 'json'

def data(node)
  case node
  when Psych::Nodes::Scalar
    node.value
  when Psych::Nodes::Sequence
    node.children.map { |v| data(v) }
  when Psych::Nodes::Mapping
    result = {}
    node.children.each_slice(2) do |key, value|
      raise ArgumentError unless key.is_a?(Psych::Nodes::Scalar)
      raise ArgumentError if result.key?(key.value) || key.value == '<<'
      result[key.value] = data(value)
    end
    result
  else
    raise ArgumentError
  end
end

def metadata(path)
  docs = Psych.parse_stream(File.binread(path)).children
  raise ArgumentError unless docs.length == 1
  input = data(docs.first.root)
  raise ArgumentError unless input.is_a?(Hash) && input['jobs'].is_a?(Hash)
  event = input['on']
  events = event.is_a?(Hash) ? event.keys : Array(event)
  config = event.is_a?(Hash) ? event['workflow_run'] : nil
  names = config.is_a?(Hash) ? Array(config['workflows']) : []
  raise ArgumentError unless names.all? { |s| s.is_a?(String) }
  refs = input['jobs'].values.flat_map do |job|
    next [] unless job.is_a?(Hash) && job['steps'].is_a?(Array)
    job['steps'].select { |s| s.is_a?(Hash) }.map { |s| s['uses'] }
  end
  actions = refs.grep(String).select { |s| s.include?('@') }.map { |s| s.split('@').first.downcase }
  {name: input['name'], events: events, workflows: names.uniq, actions: actions.uniq}
rescue Psych::Exception, ArgumentError, SystemStackError
  nil
end

puts JSON.generate(JSON.parse(STDIN.read).transform_values { |path| metadata(path) })
