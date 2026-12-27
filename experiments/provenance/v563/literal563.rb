# Read inert syntax nodes only. Never instantiate tagged objects or run a workflow.
require 'json'
require 'psych'
require 'digest'

def require_valid(t)
  raise ArgumentError unless t
end

def tree(node)
  require_valid(node.tag.nil? && node.anchor.nil?)
  case node
  when Psych::Nodes::Mapping
    table = {}
    node.children.each_slice(2) do |k, v|
      key = tree(k)
      require_valid(key.is_a?(String) && !table.key?(key) && key != '<<')
      table[key] = tree(v)
    end
    table
  when Psych::Nodes::Sequence
    node.children.map { |n| tree(n) }
  when Psych::Nodes::Scalar
    node.value
  else
    raise ArgumentError
  end
end

def literal?(name)
  name.is_a?(String) && name.match?(/\A[A-Za-z_][A-Za-z0-9_.-]*\z/) &&
    !name.match?(/\A(y|n|yes|no|true|false|on|off|null)\z/i)
end

def extract(raw, which)
  docs = Psych.parse_stream(raw).children
  require_valid(docs.length == 1)
  jobs = tree(docs.first.root).fetch('jobs')
  require_valid(jobs.is_a?(Hash))
  role = ['upload','download'].fetch(which)
  sites=[]
  jobs.each do |id, job|
    require_valid(job.is_a?(Hash) && id.match?(/\A[A-Za-z_][A-Za-z0-9_-]*\z/))
    steps = job.fetch('steps', [])
    require_valid(steps.is_a?(Array))
    steps.each_with_index do |step,i|
      require_valid(step.is_a?(Hash))
      next unless step.fetch('uses','').match?(/\Aactions\/#{role}-artifact@[^\s]+\z/i)
      args = step.fetch('with',{})
      require_valid(args.is_a?(Hash))
      name = args['name']
      other = which == 1 && (args.key?('pattern') || args.key?('artifact-ids'))
      sites << [id,i,(literal?(name) && !other ? name : nil)]
    end
  end
  sites
rescue Psych::SyntaxError, KeyError, ArgumentError, NoMethodError, SystemStackError
  nil
end

paths = JSON.parse(STDIN.read)
puts JSON.generate(paths.map do |pair|
  pair.each_with_index.map do |(filename, digest), side|
    raw = File.binread(filename)
    raise 'definition digest' unless Digest::SHA256.hexdigest(raw) == digest
    extract(raw,side)
  end
end)
