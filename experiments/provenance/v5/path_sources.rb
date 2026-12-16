# Surface classification only. Do not execute any steps or retain script bodies.
require 'psych'
require 'json'
require 'digest'

def scalar(x)
  x.value if x.is_a?(Psych::Nodes::Scalar)
end

def map(x)
  return {} unless x.is_a?(Psych::Nodes::Mapping)
  x.children.each_slice(2).map { |k, v| [scalar(k),v] }.to_h
end

def shell_kind(script)
  case script
  when /\$\(\s*npm\s+config\s+get\s+cache\b/ then 'npm-cache'
  when /\$\(\s*yarn\s+cache\s+dir\b/ then 'yarn-cache'
  when /\$\(\s*pnpm\s+store\s+path\b/ then 'pnpm-cache'
  when /\$\(/ then 'command-'+script.scan(/\$\(\s*([\w.-]+)/).flatten.map { |c| %w[npm yarn pnpm pip pip3 python python3 dotnet go cargo echo rustc mvn].include?(c) ? c : 'external' }.uniq.sort.join('-')
  when /\$(GITHUB_WORKSPACE|RUNNER_TEMP|HOME)\b/ then 'root-variable'
  when /\$(GITHUB_OUTPUT|GITHUB_ENV)\b/ then 'command-file'
  else 'other'
  end
end

counts = Hash.new(0)
File.foreach(ARGV.fetch(0)) do |line|
  r = JSON.parse(line)
  sites = r['after']['sites'].select { |x| x['diag'].include?('workspace-path') && x['status']=='none' }
  next if sites.empty?
  body = File.read("outputs/provenance-v2/files/#{r['sha']}.yml")
  raise unless r['sha']==Digest::SHA256.hexdigest(body)
  doc = map(Psych.parse(body).root)
  map(doc['jobs']).each do |j, job|
    steps = map(job)['steps']
    next unless steps.is_a?(Psych::Nodes::Sequence)
    sub = steps.children.map { |x| map(x) }
    sub.each_with_index do |step, index|
      site = sites.find { |x| x['src']=="jobs.#{j}.steps[#{index}]" }
      next unless site
      path = scalar(map(step['with'])['path']).to_s
      expr = path[/\$\{\{\s*steps\.([-\w]+)\.outputs\./i,1]
      env = path[/\$\{\{\s*env\.([-\w]+)/i,1]
      family = 'other'
      prior = sub[0...index]
      if expr
        src = prior.reverse.find { |x| scalar(x['id']).to_s.casecmp?(expr) }
        family = if !src then 'unresolved-id'
                 elsif src['uses'] then 'action-output'
                 else shell_kind(scalar(src['run']).to_s)
                 end
      elsif env
        declared = [step, map(job), doc].map { |scope| scalar(map(scope['env'])[env]) }.compact.first
        writer = prior.reverse.find { |x| scalar(x['run']).to_s.include?(env+'=') }
        family = if writer then 'env-'+shell_kind(scalar(writer['run']))
                 elsif declared then declared.include?('$'+'{{') ? 'env-expression-'+declared.scan(/\$\{\{\s*(\w+(?:\.\w+)?)/).flatten.map { |v| %w[runner.os runner.temp github.workspace github.sha github.ref github.run_id github.run_number github.job github.event_name runner.arch github.repository].include?(v) ? v : v.split('.').first }.uniq.sort.join('-') : 'env-literal'
                 else 'env-unresolved'
                 end
      elsif path.start_with?('/') then family = 'absolute'
      elsif path.include?('..') then family = 'parent'
      end
      counts[[site['action'],family].join('/')] += 1
    end
  end
end
puts JSON.pretty_generate(counts.sort.to_h)
