# Only the literal research grammar. No YAML object construction or implicit YAML 1.1 "on".
require "psych"
require "json"
def term(node)
  raise "anchor/tag" if node.anchor || node.tag
  case node
  when Psych::Nodes::Mapping
    values = {}
    node.children.each_slice(2) do |k, v|
      name = term(k)
      raise "invalid/duplicate key" if !name.is_a?(String) || values.key?(name) || name == "<<"
      values[name] = term(v)
    end
    values
  when Psych::Nodes::Sequence
    node.children.map { |x| term(x) }
  when Psych::Nodes::Scalar
    return node.value == "true" if node.plain && ["true", "false"].include?(node.value)
    node.value
  else
    raise "unexpected syntax"
  end
end
STDOUT.sync = true
STDIN.each_line do |line|
  begin
    pair = JSON.parse(line).map do |text|
      docs = Psych.parse_stream(text).children
      raise "expected one document" unless docs.size == 1
      term(docs.first.root)
    end
    puts JSON.generate(pair)
  rescue StandardError
    puts "null"
  end
end
